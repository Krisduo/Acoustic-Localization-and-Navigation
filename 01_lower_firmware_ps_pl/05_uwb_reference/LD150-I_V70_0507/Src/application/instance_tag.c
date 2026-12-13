#include "instance.h"

/* poll数据帧格式 */
static uint8_t tx_poll_msg[POLL_MSG_LEN] =
{
    0x41, 0x88, 0, 0xCA, 0xDE,
    0xFF, 0xFF, 0x00, 0x00,
    FUNC_CODE_POLL,
    0x00, 0x00, 0x00, 0x00
};

/* final数据帧格式 */
static uint8_t tx_final_msg[FIANL_MSG_LEN] =
{
    0x41, 0x88, 0, 0xCA, 0xDE,
    0xFF, 0xFF, 0x00, 0x00,
    FUNC_CODE_FINAL,
    0X00
};

/* 接收数据buffer */
static uint8_t rx_buffer[FRAME_LEN_MAX];
static volatile uint16_t rx_len = 0;

static uint8_t resp_expect = MAX_AHCHOR_NUMBER;
static int tagSleepCorrection_ms = 0;
uint32_t volatile next_period_time = 0;
uint8_t Correction_flag = 0;

/* TWR时间戳，用于计算飞行时间 */
static uint64_t poll_tx_ts;
static uint64_t resp_rx_ts[MAX_AHCHOR_NUMBER];
static uint64_t final_tx_ts;

/* 发送和接收数据中断标志 */
static volatile uint8_t rx_status = RX_WAIT;
static volatile uint8_t tx_status = TX_WAIT;

/* 防止TWR流程和空闲广播接收流程冲突 */
static volatile uint8_t uwb_busy = 0;

static uint8_t resp_valid = 0x00;
uint32 diff_time;

static uint8_t led_flag = 0;
static uint32_t led_time = 0;

/* system_flag 如果由中断置位，也建议 volatile */
volatile uint8_t uwb_flag = 0;
uint8_t max_anchor_num = MAX_AHCHOR_NUMBER;

static void sonic_rx_pulse(void)
{
    HAL_GPIO_WritePin(GPIOA, GPIO_PIN_10, GPIO_PIN_SET);
    usleep(SONIC_RX_PULSE_US);
    HAL_GPIO_WritePin(GPIOA, GPIO_PIN_10, GPIO_PIN_RESET);
}

void tag_app(void)
{
    switch (state)
    {
        case STA_INIT_IDLE_RX:
        {
            /*
             * 节点空闲时打开接收机，监听基站的FUNC_CODE_SONIC_SYNC广播。
             */
            uwb_busy = 0;

            HAL_GPIO_WritePin(GPIOA, GPIO_PIN_10, GPIO_PIN_RESET);
            HAL_GPIO_WritePin(GPIOA, GPIO_PIN_11, GPIO_PIN_RESET);

            dwt_enableframefilter(DWT_FF_DATA_EN | DWT_FF_ACK_EN);
            dwt_setpreambledetecttimeout(0);
            dwt_setrxtimeout(0);

            rx_status = RX_WAIT;
            rx_len = 0;
            memset(rx_buffer, 0, sizeof(rx_buffer));

            int ret = dwt_rxenable(DWT_START_RX_IMMEDIATE);
            if (ret == DWT_ERROR)
            {
                state = STA_IDLE;
                break;
            }

            state = STA_WAIT_IDLE_RX;
            break;
        }

        case STA_WAIT_IDLE_RX:
        {
            /*
             * uwb_flag触发普通TWR流程。
             * 进入TWR前关闭当前RX，避免和空闲广播接收冲突。
             */
            if ((uwb_flag == 1) && (uwb_busy == 0))
            {
                uwb_flag = 0;
                uwb_busy = 1;

                dwt_forcetrxoff();
                state = STA_SEND_POLL;
                break;
            }

            if (rx_status == RX_OK)
            {
                rx_status = RX_WAIT;
                state = STA_RECV_IDLE_RX;
            }
            else if ((rx_status == RX_TIMEOUT) || (rx_status == RX_ERROR))
            {
                rx_status = RX_WAIT;
                state = STA_INIT_IDLE_RX;
            }

            break;
        }

        case STA_RECV_IDLE_RX:
        {
            if ((rx_buffer[FUNC_CODE_IDX] == FUNC_CODE_SONIC_SYNC) && (rx_len >= SONIC_SYNC_MSG_LEN))
            {
                uint8_t src_anc_id = rx_buffer[SONIC_SYNC_SRC_ID_IDX];

                sonic_anchor_id = src_anc_id;

                /*
                 * 节点收到基站超声同步广播：
                 * 解析基站ID，短暂拉高PA10，启动超声接收。
                 * 不回应，不进入TWR。
                 */
                sonic_rx_pulse();
            }

            state = STA_INIT_IDLE_RX;
            break;
        }

        case STA_SEND_POLL:
        {
            uwb_busy = 1;

            if (inst_slot_number > 1)
            {
                diff_time += (tag_id + 1);
                if (diff_time > inst_one_slot_time * inst_slot_number / 2)
                {
                    diff_time = 0;
                }
            }
            else
            {
                diff_time = 0;
            }

            range_nb++;

            tx_poll_msg[SEQ_NB_IDX] = frame_seq_nb++;
            tx_poll_msg[PANID_IDX] = (uint8_t)PAN_ID;
            tx_poll_msg[PANID_IDX + 1] = (uint8_t)(PAN_ID >> 8);
            tx_poll_msg[RANGE_NB_IDX] = range_nb;
            tx_poll_msg[SENDER_SHORT_ADD_IDX] = tag_id;
            tx_poll_msg[FUNC_CODE_IDX] = FUNC_CODE_POLL;
            tx_poll_msg[POLL_MSG_SOS_IDX] = sos;

            if (alarm > 0)
            {
                alarm = 1;
            }

            tx_poll_msg[POLL_MSG_ALARM_STA_IDX] = alarm;

#if defined(ANCRANGE)
            if (ancrange_flag > 0)
            {
                battery = 0xff;
            }
#endif

            tx_poll_msg[POLL_MSG_BATTERY_IDX] = battery;

            /*
             * 旧的user_data超声触发逻辑不再使用。
             * 这里保留用户字节打包，但不再用它控制PA10/PA11。
             */
            for (int i = 0; i < 10; i++)
            {
                tx_poll_msg[POLL_MSG_USER_IDX + i] = user_data[i];
            }

            range_time = portGetTickCnt();

            dwt_writetxdata(POLL_MSG_LEN + FCS_LEN, tx_poll_msg, 0);
            dwt_writetxfctrl(POLL_MSG_LEN + FCS_LEN, 0, 1);

            tx_status = TX_WAIT;

            int ret = dwt_starttx(DWT_START_TX_IMMEDIATE);
            if (ret == DWT_ERROR)
            {
                next_period_time = range_time + inst_one_slot_time * inst_slot_number + ((Correction_flag == 1) ? 0 : diff_time);

                uwb_busy = 0;
                state = STA_INIT_IDLE_RX;

                led_off(LED3);
                led_off(LED2);
                led_toggle(LED1);
                break;
            }

            uint32_t tx_start_tick = HAL_GetTick();
            while (tx_status == TX_WAIT)
            {
                if ((HAL_GetTick() - tx_start_tick) > 10)
                {
                    break;
                }
            }

            tx_status = TX_WAIT;

            poll_tx_ts = get_tx_timestamp_u64();

            resp_expect = MAX_AHCHOR_NUMBER;
            resp_valid = 0;

            memset(rx_buffer, 0, sizeof(rx_buffer));

            dwt_setrxtimeout(inst_resp_rx_timeout);
            dwt_setpreambledetecttimeout(PRE_TIMEOUT);

            uint32_t resp_rx_time = 0;

            if (inst_dataRate == DWT_BR_110K)
            {
                resp_rx_time = (poll_tx_ts + (FIRST_RESP_SEND_110K * UUS_TO_DWT_TIME)) >> 8;
            }
            else if (inst_dataRate == DWT_BR_6M8)
            {
                resp_rx_time = (poll_tx_ts + (FIRST_RESP_SEND_6P8M * UUS_TO_DWT_TIME)) >> 8;
            }
            else if (inst_dataRate == DWT_BR_850K)
            {
                resp_rx_time = (poll_tx_ts + (FIRST_RESP_SEND_850K * UUS_TO_DWT_TIME)) >> 8;
            }
            else
            {
                next_period_time = range_time + inst_one_slot_time * inst_slot_number + ((Correction_flag == 1) ? 0 : diff_time);

                uwb_busy = 0;
                state = STA_INIT_IDLE_RX;
                break;
            }

            dwt_setdelayedtrxtime(resp_rx_time);

            ret = dwt_rxenable(DWT_START_RX_DELAYED);
            if (ret == DWT_ERROR)
            {
                next_period_time = range_time + inst_one_slot_time * inst_slot_number + ((Correction_flag == 1) ? 0 : diff_time);

                uwb_busy = 0;
                state = STA_INIT_IDLE_RX;

                led_off(LED3);
                led_off(LED2);
                led_toggle(LED1);
                break;
            }

            alarm = 0;

            for (int i = 0; i < 10; i++)
            {
                user_data[i] = 0;
            }

#if defined(ANCRANGE)
            if (ancrange_flag == 2)
            {
                ancrange_count--;
            }
#endif

            rx_status = RX_WAIT;
            state = STA_WAIT_RESP;
            break;
        }

        case STA_WAIT_RESP:
        {
            if (rx_status == RX_OK)
            {
                state = STA_RECV_RESP;
            }
            else if ((rx_status == RX_TIMEOUT) || (rx_status == RX_ERROR))
            {
                state = STA_RECV_RESP;
            }

            if (portGetTickCnt() >= (range_time + 50))
            {
                HAL_NVIC_SystemReset();
            }

            break;
        }

        case STA_RECV_RESP:
        {
            static uint8_t resp_recved = 0;
            static uint8_t no_resp_count = 0;

            if ((rx_status == RX_OK) && (rx_buffer[FUNC_CODE_IDX] != FUNC_CODE_RESP))
            {
                next_period_time = range_time + inst_one_slot_time * inst_slot_number + ((Correction_flag == 1) ? 0 : diff_time);

                uwb_busy = 0;
                state = STA_INIT_IDLE_RX;

                led_off(LED3);
                led_off(LED2);
                led_toggle(LED1);
            }
            else
            {
                if (rx_buffer[FUNC_CODE_IDX] == FUNC_CODE_RESP)
                {
                    recv_anc_id = rx_buffer[SENDER_SHORT_ADD_IDX];

                    if (rx_buffer[RANGE_NB_IDX] == range_nb)
                    {
                        resp_valid = resp_valid | (0x01 << recv_anc_id);
                        resp_rx_ts[recv_anc_id] = get_rx_timestamp_u64();

                        resp_recved++;

                        distance_report[recv_anc_id]  = (int32_t)rx_buffer[RESP_MSG_PREV_DIS_IDX] << 24;
                        distance_report[recv_anc_id] += (int32_t)rx_buffer[RESP_MSG_PREV_DIS_IDX + 1] << 16;
                        distance_report[recv_anc_id] += (int32_t)rx_buffer[RESP_MSG_PREV_DIS_IDX + 2] << 8;
                        distance_report[recv_anc_id] += (int32_t)rx_buffer[RESP_MSG_PREV_DIS_IDX + 3];

                        group_report[recv_anc_id] = rx_buffer[RESP_MSG_GROUP_IDX] & 0x7f;
                    }

                    alarm += rx_buffer[RESP_MSG_ALARM_IDX];

                    if ((rx_buffer[RESP_MSG_GROUP_IDX] != 0xff) &&
                        ((rx_buffer[RESP_MSG_GROUP_IDX] & 0x80) == 0x80))
                    {
                        tagSleepCorrection_ms = (int16)(((uint16)rx_buffer[RESP_MSG_SLEEP_COR_IDX] << 8) +
                                                        rx_buffer[RESP_MSG_SLEEP_COR_IDX + 1]);

                        Correction_flag = 1;

                        dwt_rxdiag_t rx_diag;
                        dwt_readdiagnostics(&rx_diag);
                        rx_power = rx_diag.rxPower;
                    }
                }

                resp_expect--;

                if (resp_expect == 0)
                {
                    if (resp_recved == 0)
                    {
                        if ((sos == 0) && (alarm == 0))
                        {
                            led_off(LED3);
                            led_off(LED2);
                            led_toggle(LED1);
                        }

                        no_resp_count++;

                        if (no_resp_count > 10)
                        {
                            Correction_flag = 0;
                            no_resp_count = 0;
                        }

                        next_period_time = range_time + inst_one_slot_time * inst_slot_number + ((Correction_flag == 1) ? 0 : diff_time);

                        range_status = RANGE_ERROR;

                        resp_recved = 0;
                        uwb_busy = 0;
                        state = STA_INIT_IDLE_RX;
                        break;
                    }
                    else
                    {
                        if ((sos == 0) && (alarm == 0))
                        {
                            led_off(LED1);
                            led_off(LED2);
                            led_toggle(LED3);
                        }

                        state = STA_SEND_FINAL;
                        resp_recved = 0;
                        no_resp_count = 0;
                    }
                }
                else
                {
                    uint32_t resp_rx_time = 0;

                    if (inst_dataRate == DWT_BR_110K)
                    {
                        resp_rx_time = (poll_tx_ts + ((FIRST_RESP_SEND_110K + (MAX_AHCHOR_NUMBER - resp_expect) * inst_data_interval) * UUS_TO_DWT_TIME)) >> 8;
                    }
                    else if (inst_dataRate == DWT_BR_6M8)
                    {
                        resp_rx_time = (poll_tx_ts + ((FIRST_RESP_SEND_6P8M + (MAX_AHCHOR_NUMBER - resp_expect) * inst_data_interval) * UUS_TO_DWT_TIME)) >> 8;
                    }
                    else if (inst_dataRate == DWT_BR_850K)
                    {
                        resp_rx_time = (poll_tx_ts + ((FIRST_RESP_SEND_850K + (MAX_AHCHOR_NUMBER - resp_expect) * inst_data_interval) * UUS_TO_DWT_TIME)) >> 8;
                    }
                    else
                    {
                        next_period_time = range_time + inst_one_slot_time * inst_slot_number + ((Correction_flag == 1) ? 0 : diff_time);

                        uwb_busy = 0;
                        state = STA_INIT_IDLE_RX;
                        break;
                    }

                    dwt_setdelayedtrxtime(resp_rx_time);

                    int ret = dwt_rxenable(DWT_START_RX_DELAYED);
                    if (ret == DWT_ERROR)
                    {
                        next_period_time = range_time + inst_one_slot_time * inst_slot_number + ((Correction_flag == 1) ? 0 : diff_time);

                        uwb_busy = 0;
                        state = STA_INIT_IDLE_RX;
                        break;
                    }

                    state = STA_WAIT_RESP;
                }
            }

            rx_status = RX_WAIT;
            break;
        }

        case STA_SEND_FINAL:
        {
            uint64_t final_tx_time = 0;

            if (inst_dataRate == DWT_BR_110K)
            {
                final_tx_time = poll_tx_ts + inst_poll2final_time + TAG_FINALE_SEND_BACK_110K * UUS_TO_DWT_TIME;
            }
            else if (inst_dataRate == DWT_BR_6M8)
            {
                final_tx_time = poll_tx_ts + inst_poll2final_time + TAG_FINALE_SEND_BACK_6P8M * UUS_TO_DWT_TIME;
            }
            else if (inst_dataRate == DWT_BR_850K)
            {
                final_tx_time = poll_tx_ts + inst_poll2final_time + TAG_FINALE_SEND_BACK_850K * UUS_TO_DWT_TIME;
            }
            else
            {
                next_period_time = range_time + inst_one_slot_time * inst_slot_number;

                uwb_busy = 0;
                state = STA_INIT_IDLE_RX;
                break;
            }

            final_tx_time = final_tx_time >> 8;

            dwt_setdelayedtrxtime((uint32)final_tx_time);

            final_tx_ts = (((uint64_t)(final_tx_time & 0xFFFFFFFEUL)) << 8) + ant_dly;

            final_msg_set_ts(&tx_final_msg[FINAL_MSG_POLL_TX_TS_IDX], poll_tx_ts);
            final_msg_set_ts(&tx_final_msg[FINAL_MSG_FINAL_TX_TS_IDX], final_tx_ts);

            for (int i = 0; i < MAX_AHCHOR_NUMBER; i++)
            {
                final_msg_set_ts(&tx_final_msg[FINAL_MSG_RESP1_RX_TS_IDX + i * (FINAL_MSG_TS_LEN + 1)], resp_rx_ts[i]);
            }

            tx_final_msg[SEQ_NB_IDX] = frame_seq_nb++;
            tx_final_msg[PANID_IDX] = (uint8_t)PAN_ID;
            tx_final_msg[PANID_IDX + 1] = (uint8_t)(PAN_ID >> 8);
            tx_final_msg[RANGE_NB_IDX] = range_nb;
            tx_final_msg[SENDER_SHORT_ADD_IDX] = tag_id;
            tx_final_msg[FINAL_MSG_FINAL_VALID_IDX] = resp_valid;
            tx_final_msg[FUNC_CODE_IDX] = FUNC_CODE_FINAL;

            for (int i = 0; i < MAX_AHCHOR_NUMBER; i++)
            {
                tx_final_msg[FINAL_MSG_A0_GROUP_ID_IDX + i * 5] = group_report[i];
            }

            dwt_writetxdata(FIANL_MSG_LEN + FCS_LEN, tx_final_msg, 0);
            dwt_writetxfctrl(FIANL_MSG_LEN + FCS_LEN, 0, 1);

            tx_status = TX_WAIT;

            int ret = dwt_starttx(DWT_START_TX_DELAYED);
            if (ret == DWT_ERROR)
            {
                next_period_time = range_time + inst_one_slot_time * inst_slot_number;

                uwb_busy = 0;
                state = STA_INIT_IDLE_RX;
                break;
            }

            uint32_t tx_start_tick = HAL_GetTick();
            while (tx_status == TX_WAIT)
            {
                if ((HAL_GetTick() - tx_start_tick) > 10)
                {
                    break;
                }
            }

            tx_status = TX_WAIT;

            range_status = RANGE_TWR_OK;

            next_period_time = range_time + inst_one_slot_time * inst_slot_number + tagSleepCorrection_ms;
            tagSleepCorrection_ms = 0;

            uwb_busy = 0;
            state = STA_INIT_IDLE_RX;

#if defined(USE_IMUIC)
            ICM20948_task();
#endif

            break;
        }

        case STA_IDLE:
        {
            static unsigned long nowtime;
            nowtime = portGetTickCnt();

#if defined(ANCRANGE)
            if ((ancrange_count == 0) && (ancrange_flag == 2))
            {
                dev_id = temp_dev_id;
                instance_mode = ANCHOR;
                ancrange_flag = 0;
                set_instance();
                break;
            }

            if (ancrange_flag == 1)
            {
                if (nowtime % (inst_one_slot_time * inst_slot_number) == 0)
                {
                    ancrange_flag = 2;
                    dwt_forcetrxoff();
                    break;
                }
            }
            else
#endif
            {
                if ((uwb_flag == 1) && (uwb_busy == 0))
                {
                    dwt_forcetrxoff();

                    battery = 0;

                    if (USE_CW2015 == 1)
                    {
                        battery = cw2015_read_battery();
                    }

                    uwb_flag = 0;
                    uwb_busy = 1;
                    state = STA_SEND_POLL;
                    break;
                }

                /*
                 * 没有TWR触发时，进入空闲监听，等待基站的超声同步广播。
                 */
                state = STA_INIT_IDLE_RX;
            }

            if ((portGetTickCnt() % 200 == 0) &&
                (portGetTickCnt() > (led_time + 5)) &&
                ((sos == 1) || (alarm > 0)))
            {
                led_time = portGetTickCnt();

                if (led_flag)
                {
                    led_on(LED1);
                    led_off(LED2);
                    led_off(LED3);
                }
                else
                {
                    led_off(LED1);
                    led_on(LED2);
                    led_off(LED3);
                }

                led_flag = !led_flag;
            }

            break;
        }

        default:
            break;
    }
}

void tag_rx_ok_cb(const dwt_cb_data_t *cb_data)
{
    rx_status = RX_OK;

    if (cb_data->datalength <= FRAME_LEN_MAX)
    {
        rx_len = cb_data->datalength;
        dwt_readrxdata(rx_buffer, cb_data->datalength, 0);
    }
    else
    {
        rx_len = 0;
    }

    UNUSED(cb_data);
}

void tag_rx_to_cb(const dwt_cb_data_t *cb_data)
{
    rx_status = RX_TIMEOUT;
    UNUSED(cb_data);
}

void tag_rx_err_cb(const dwt_cb_data_t *cb_data)
{
    rx_status = RX_ERROR;
    UNUSED(cb_data);
}

void tag_tx_conf_cb(const dwt_cb_data_t *cb_data)
{
    tx_status = TX_OK;
    UNUSED(cb_data);
}