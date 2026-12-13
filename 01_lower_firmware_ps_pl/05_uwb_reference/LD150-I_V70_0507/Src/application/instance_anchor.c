#include "instance.h"

extern double dwt_getrangebias(uint8 chan, float range, uint8 prf);

/* RESP数据帧格式 */
static uint8_t tx_resp_msg[RESP_MSG_LEN] =
{
    0x41, 0x88, 0, 0xCA, 0xDE,
    0x00, 0x00, 0x00, 0x80,
    FUNC_CODE_RESP,
    0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00
};

#if defined (ANCRANGE)
static uint8_t tx_sync_msg[SYNC_MSG_LEN] =
{
    0x41, 0x88, 0, 0xCA, 0xDE,
    0x00, 0x80, 0x00, 0x80,
    FUNC_CODE_SYNC
};
#endif

/* 超声同步广播帧：触发基站发送，其他基站/节点只接收，不回应 */
static uint8_t tx_sonic_sync_msg[SONIC_SYNC_MSG_LEN] =
{
    0x41, 0x88, 0,
    0xCA, 0xDE,
    0xFF, 0xFF,       /* receiver short address: broadcast */
    0x00, 0x80,       /* sender short address */
    FUNC_CODE_SONIC_SYNC,
    0x00              /* source anchor id */
};

/* 接收数据buffer */
static uint8_t rx_buffer[FRAME_LEN_MAX];
static volatile uint16_t rx_len = 0;

/* TWR时间戳，用于计算飞行时间 */
static uint64_t poll_rx_ts;
static uint64_t resp_tx_ts;
static uint64_t final_rx_ts;

/* 发送和接收数据中断标志 */
static volatile uint8_t rx_status = RX_WAIT;
static volatile uint8_t tx_status = TX_WAIT;

/* 防止超声流程和TWR流程互相打断 */
static volatile uint8_t uwb_busy = 0;

/* 保存当前ID标签的测距值，下次发送resp时发给标签 */
typedef struct {
    uint8_t range_nb;
    int32_t distance;
} prev_range_t;

static prev_range_t prev_range[MAX_TAG_LIST_SIZE];
static uint8_t resp_valid = 0x00;
static uint8_t sr, rr;

static void sonic_tx_pulse(void)
{
    HAL_GPIO_WritePin(GPIOA, GPIO_PIN_11, GPIO_PIN_SET);
    usleep(SONIC_TX_PULSE_US);
    HAL_GPIO_WritePin(GPIOA, GPIO_PIN_11, GPIO_PIN_RESET);
}

static void sonic_rx_pulse(void)
{
    HAL_GPIO_WritePin(GPIOA, GPIO_PIN_10, GPIO_PIN_SET);
    usleep(SONIC_RX_PULSE_US);
    HAL_GPIO_WritePin(GPIOA, GPIO_PIN_10, GPIO_PIN_RESET);
}

void anchor_app(void)
{
    switch (state)
    {
        case STA_INIT_POLL_SYNC:
        {
            uwb_busy = 0;

            dwt_enableframefilter(DWT_FF_DATA_EN | DWT_FF_ACK_EN);
            dwt_setpreambledetecttimeout(0);
            dwt_setrxtimeout(0);

            rx_status = RX_WAIT;
            rx_len = 0;

            int ret = dwt_rxenable(DWT_START_RX_IMMEDIATE);
            if (ret == DWT_ERROR)
            {
                state = STA_INIT_POLL_SYNC;
                break;
            }

            state = STA_WAIT_POLL_SYNC;
            break;
        }

        case STA_WAIT_POLL_SYNC:
        {
            /*
             * 只在基站空闲等待POLL/SYNC时处理超声触发。
             * 不在RESP/FINAL流程中途打断UWB。
             */
            if ((sonic_flag == 1) && (uwb_busy == 0))
            {
                sonic_flag = 0;
                uwb_busy = 1;

                dwt_forcetrxoff();
                state = STA_SEND_SONIC_SYNC;
                break;
            }

            if (rx_status == RX_OK)
            {
                rx_status = RX_WAIT;
                state = STA_RECV_POLL_SYNC;
            }
            else if ((rx_status == RX_TIMEOUT) || (rx_status == RX_ERROR))
            {
                rx_status = RX_WAIT;
                state = STA_INIT_POLL_SYNC;
            }

#if defined (ANCRANGE)
            static uint32_t next_sync_time = 0;

            if (dev_id == 0)
            {
                if ((portGetTickCnt() > next_sync_time) && (ancrange_flag == 2))
                {
                    ancrange_flag = 1;
                    target_ancid++;
                    if (target_ancid >= MAX_AHCHOR_NUMBER)
                    {
                        target_ancid = 1;
                    }
                }
                else if ((ancrange_flag == 1) && (anc_id == 0))
                {
                    next_sync_time = portGetTickCnt() + inst_one_slot_time * inst_slot_number * (ANC_RANGE_COUNT + 0);
                    ancrange_flag = 2;

                    dwt_forcetrxoff();
                    uwb_busy = 1;
                    state = STA_SEND_SYNC;
                }
            }
#endif
            break;
        }

        case STA_SEND_SONIC_SYNC:
        {
            /*
             * 触发基站：
             * 1. 发送包含自身ID的UWB广播包
             * 2. 同时短暂拉高PA11，启动超声发送
             */
            tx_sonic_sync_msg[SEQ_NB_IDX] = frame_seq_nb++;
            tx_sonic_sync_msg[PANID_IDX] = (uint8_t)PAN_ID;
            tx_sonic_sync_msg[PANID_IDX + 1] = (uint8_t)(PAN_ID >> 8);

            tx_sonic_sync_msg[RECEIVER_SHORT_ADD_IDX] = 0xFF;
            tx_sonic_sync_msg[RECEIVER_SHORT_ADD_IDX + 1] = 0xFF;

            tx_sonic_sync_msg[SENDER_SHORT_ADD_IDX] = anc_id;
            tx_sonic_sync_msg[FUNC_CODE_IDX] = FUNC_CODE_SONIC_SYNC;
            tx_sonic_sync_msg[SONIC_SYNC_SRC_ID_IDX] = anc_id;

            dwt_writetxdata(SONIC_SYNC_MSG_LEN + FCS_LEN, tx_sonic_sync_msg, 0);
            dwt_writetxfctrl(SONIC_SYNC_MSG_LEN + FCS_LEN, 0, 1);

            tx_status = TX_WAIT;

            HAL_GPIO_WritePin(GPIOA, GPIO_PIN_11, GPIO_PIN_SET);

            int ret = dwt_starttx(DWT_START_TX_IMMEDIATE);
            if (ret == DWT_ERROR)
            {
                HAL_GPIO_WritePin(GPIOA, GPIO_PIN_10, GPIO_PIN_RESET);
                tx_status = TX_WAIT;
                dwt_forcetrxoff();

                uwb_busy = 0;
                state = STA_INIT_POLL_SYNC;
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

            usleep(SONIC_TX_PULSE_US);
            HAL_GPIO_WritePin(GPIOA, GPIO_PIN_11, GPIO_PIN_RESET);

            uwb_busy = 0;
            state = STA_INIT_POLL_SYNC;
            break;
        }

#if defined (ANCRANGE)
        case STA_SEND_SYNC:
        {
            tx_sync_msg[SEQ_NB_IDX] = frame_seq_nb++;
            tx_sync_msg[PANID_IDX] = (uint8_t)PAN_ID;
            tx_sync_msg[PANID_IDX + 1] = (uint8_t)(PAN_ID >> 8);
            tx_sync_msg[SENDER_SHORT_ADD_IDX] = anc_id;
            tx_sync_msg[RECEIVER_SHORT_ADD_IDX] = target_ancid;
            tx_sync_msg[FUNC_CODE_IDX] = FUNC_CODE_SYNC;

            uint32_t now_time = portGetTickCnt();

            tx_sync_msg[SYNC_MSG_TIME_IDX + 0] = now_time;
            tx_sync_msg[SYNC_MSG_TIME_IDX + 1] = now_time >> 8;
            tx_sync_msg[SYNC_MSG_TIME_IDX + 2] = now_time >> 16;
            tx_sync_msg[SYNC_MSG_TIME_IDX + 3] = now_time >> 24;

            dwt_writetxdata(SYNC_MSG_LEN + FCS_LEN, tx_sync_msg, 0);
            dwt_writetxfctrl(SYNC_MSG_LEN + FCS_LEN, 0, 1);

            tx_status = TX_WAIT;

            int ret = dwt_starttx(DWT_START_TX_IMMEDIATE);
            if (ret == DWT_ERROR)
            {
                dwt_forcetrxoff();
                uwb_busy = 0;
                state = STA_INIT_POLL_SYNC;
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
            uwb_busy = 0;
            state = STA_INIT_POLL_SYNC;
            break;
        }
#endif

        case STA_RECV_POLL_SYNC:
        {
            if (rx_buffer[FUNC_CODE_IDX] == FUNC_CODE_POLL)
            {
                range_nb = rx_buffer[RANGE_NB_IDX];
                recv_tag_id = rx_buffer[SENDER_SHORT_ADD_IDX];
                sos = rx_buffer[POLL_MSG_SOS_IDX];

                if (sos > 1)
                {
                    sos = 0;
                }

                battery = rx_buffer[POLL_MSG_BATTERY_IDX];

                if (recv_tag_id >= inst_slot_number)
                {
                    state = STA_INIT_POLL_SYNC;
                    break;
                }

                /*
                 * 旧的user_data触发超声逻辑建议删除。
                 * 超声同步现在由FUNC_CODE_SONIC_SYNC独立完成。
                 */
                for (int i = 0; i < 10; i++)
                {
                    user_data[i] = rx_buffer[POLL_MSG_USER_IDX + i];
                }

                range_time = portGetTickCnt();
                poll_rx_ts = get_rx_timestamp_u64();

                sr = MAX_AHCHOR_NUMBER;
                rr = 0x01 << anc_id;

                uwb_busy = 1;
                state = STA_SORR_RESP;

                led_on(LED2);
                led_on(LED3);
            }
            else if ((rx_buffer[FUNC_CODE_IDX] == FUNC_CODE_SONIC_SYNC) && (rx_len >= SONIC_SYNC_MSG_LEN))
            {
                uint8_t src_anc_id = rx_buffer[SONIC_SYNC_SRC_ID_IDX];

                sonic_anchor_id = src_anc_id;

                /*
                 * 非触发基站接收到超声同步广播：
                 * 解析发送基站ID，短暂拉高PA10，启动超声接收。
                 */
                if (src_anc_id != anc_id)
                {
                    sonic_rx_pulse();
                }

                state = STA_INIT_POLL_SYNC;
            }
#if defined (ANCRANGE)
            else if (rx_buffer[FUNC_CODE_IDX] == FUNC_CODE_SYNC)
            {
                uint32_t sync_time = (uint32_t)rx_buffer[SYNC_MSG_TIME_IDX + 3] << 24;
                sync_time = sync_time | (uint32_t)rx_buffer[SYNC_MSG_TIME_IDX + 2] << 16;
                sync_time = sync_time | (uint32_t)rx_buffer[SYNC_MSG_TIME_IDX + 1] << 8;
                sync_time = sync_time | (uint32_t)rx_buffer[SYNC_MSG_TIME_IDX + 0];

                if (inst_dataRate == DWT_BR_110K)
                {
                    sync_time = sync_time + 2;
                }

                sys_time_diff = HAL_GetTick() - sync_time;
                range_nb = 0;
                ancrange_flag = 1;
                instance_mode = TAG;
                temp_dev_id = dev_id;
                dev_id = 0;
                ancrange_count = ANC_RANGE_COUNT;
                set_instance();
                break;
            }
#endif
            else
            {
                state = STA_INIT_POLL_SYNC;
            }

            break;
        }

        case STA_SORR_RESP:
        {
            if (sr > 0)
            {
                if (rr & 0x01)
                {
                    rr = 0;
                    state = STA_SEND_RESP;
                }
                else
                {
                    dwt_enableframefilter(DWT_FF_NOTYPE_EN);

                    uint64_t resp_rx_time = 0;

                    if (inst_dataRate == DWT_BR_110K)
                    {
                        resp_rx_time = poll_rx_ts + ((FIRST_RESP_SEND_110K + (MAX_AHCHOR_NUMBER - sr) * inst_data_interval) * UUS_TO_DWT_TIME);
                    }
                    else if (inst_dataRate == DWT_BR_6M8)
                    {
                        resp_rx_time = poll_rx_ts + ((FIRST_RESP_SEND_6P8M + (MAX_AHCHOR_NUMBER - sr) * inst_data_interval) * UUS_TO_DWT_TIME);
                    }
                    else if (inst_dataRate == DWT_BR_850K)
                    {
                        resp_rx_time = poll_rx_ts + ((FIRST_RESP_SEND_850K + (MAX_AHCHOR_NUMBER - sr) * inst_data_interval) * UUS_TO_DWT_TIME);
                    }
                    else
                    {
                        uwb_busy = 0;
                        state = STA_INIT_POLL_SYNC;
                        break;
                    }

                    resp_rx_time = resp_rx_time >> 8;

                    dwt_setdelayedtrxtime((uint32)resp_rx_time);
                    dwt_setrxtimeout(inst_resp_rx_timeout);
                    dwt_setpreambledetecttimeout(PRE_TIMEOUT);

                    int ret = dwt_rxenable(DWT_START_RX_DELAYED);
                    if (ret == DWT_ERROR)
                    {
                        uwb_busy = 0;
                        state = STA_INIT_POLL_SYNC;
                        break;
                    }

                    rr = rr >> 1;
                    state = STA_WAIT_RESP;
                }

                sr = sr - 1;
            }
            else
            {
                uint64_t final_rx_time = poll_rx_ts + inst_poll2final_time;
                final_rx_time = final_rx_time >> 8;

                dwt_setdelayedtrxtime((uint32)final_rx_time);
                dwt_setrxtimeout(inst_final_rx_timeout);
                dwt_setpreambledetecttimeout(PRE_TIMEOUT);

                int ret = dwt_rxenable(DWT_START_RX_DELAYED);
                if (ret == DWT_ERROR)
                {
                    uwb_busy = 0;
                    state = STA_INIT_POLL_SYNC;
                    break;
                }

                state = STA_WAIT_FINAL;
            }

            break;
        }

        case STA_SEND_RESP:
        {
            uint64_t resp_tx_time = 0;

            if (inst_dataRate == DWT_BR_110K)
            {
                resp_tx_time = poll_rx_ts + (FIRST_RESP_SEND_110K + anc_id * inst_data_interval) * UUS_TO_DWT_TIME + (ANC_RESP_SEND_BACK_110K * UUS_TO_DWT_TIME);
            }
            else if (inst_dataRate == DWT_BR_6M8)
            {
                resp_tx_time = poll_rx_ts + (FIRST_RESP_SEND_6P8M + anc_id * inst_data_interval) * UUS_TO_DWT_TIME + (ANC_RESP_SEND_BACK_6P8M * UUS_TO_DWT_TIME);
            }
            else if (inst_dataRate == DWT_BR_850K)
            {
                resp_tx_time = poll_rx_ts + (FIRST_RESP_SEND_850K + anc_id * inst_data_interval) * UUS_TO_DWT_TIME + (ANC_RESP_SEND_BACK_850K * UUS_TO_DWT_TIME);
            }
            else
            {
                uwb_busy = 0;
                state = STA_INIT_POLL_SYNC;
                break;
            }

            resp_tx_time = resp_tx_time >> 8;
            dwt_setdelayedtrxtime((uint32)resp_tx_time);

            tx_resp_msg[SEQ_NB_IDX] = frame_seq_nb++;
            tx_resp_msg[PANID_IDX] = (uint8_t)PAN_ID;
            tx_resp_msg[PANID_IDX + 1] = (uint8_t)(PAN_ID >> 8);
            tx_resp_msg[RANGE_NB_IDX] = range_nb;
            tx_resp_msg[SENDER_SHORT_ADD_IDX] = anc_id;
            tx_resp_msg[RECEIVER_SHORT_ADD_IDX] = recv_tag_id;
            tx_resp_msg[FUNC_CODE_IDX] = FUNC_CODE_RESP;

            tx_resp_msg[RESP_MSG_PREV_DIS_IDX]     = prev_range[recv_tag_id].distance >> 24;
            tx_resp_msg[RESP_MSG_PREV_DIS_IDX + 1] = prev_range[recv_tag_id].distance >> 16;
            tx_resp_msg[RESP_MSG_PREV_DIS_IDX + 2] = prev_range[recv_tag_id].distance >> 8;
            tx_resp_msg[RESP_MSG_PREV_DIS_IDX + 3] = prev_range[recv_tag_id].distance;

            if (anc_id == 0)
            {
                tx_resp_msg[RESP_MSG_GROUP_IDX] = group_id | 0x80;

                int error = 0;
                int currentSlotTime = 0;
                int expectedSlotTime = 0;
                int sframePeriod_ms = inst_one_slot_time * inst_slot_number;
                int slotDuration_ms = inst_one_slot_time;
                int tagSleepCorrection_ms = 0;

                currentSlotTime = range_time % sframePeriod_ms;
                expectedSlotTime = recv_tag_id * slotDuration_ms;
                error = expectedSlotTime - currentSlotTime;

                if (error < (-(sframePeriod_ms >> 1)))
                {
                    tagSleepCorrection_ms = sframePeriod_ms + error;
                }
                else
                {
                    tagSleepCorrection_ms = error;
                }

                tx_resp_msg[RESP_MSG_SLEEP_COR_IDX] = (tagSleepCorrection_ms >> 8) & 0xFF;
                tx_resp_msg[RESP_MSG_SLEEP_COR_IDX + 1] = tagSleepCorrection_ms & 0xFF;
            }
            else
            {
                tx_resp_msg[RESP_MSG_GROUP_IDX] = group_id & 0x7f;
                tx_resp_msg[RESP_MSG_SLEEP_COR_IDX] = 0;
                tx_resp_msg[RESP_MSG_SLEEP_COR_IDX + 1] = 0;
            }

            dwt_writetxdata(RESP_MSG_LEN + FCS_LEN, tx_resp_msg, 0);
            dwt_writetxfctrl(RESP_MSG_LEN + FCS_LEN, 0, 1);

            tx_status = TX_WAIT;

            int ret = dwt_starttx(DWT_START_TX_DELAYED);
            if (ret == DWT_ERROR)
            {
                dwt_forcetrxoff();
                uwb_busy = 0;
                state = STA_INIT_POLL_SYNC;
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
            state = STA_SORR_RESP;
            break;
        }

        case STA_WAIT_RESP:
        {
            if (rx_status == RX_OK)
            {
                rx_status = RX_WAIT;
                state = STA_RECV_RESP;
            }
            else if ((rx_status == RX_TIMEOUT) || (rx_status == RX_ERROR))
            {
                rx_status = RX_WAIT;
                state = STA_SORR_RESP;
            }

            break;
        }

        case STA_RECV_RESP:
        {
            if (rx_buffer[FUNC_CODE_IDX] == FUNC_CODE_RESP)
            {
                if (rx_buffer[RANGE_NB_IDX] == range_nb)
                {
                    if ((rx_buffer[RESP_MSG_GROUP_IDX] & 0x7f) == (group_id & 0x7f))
                    {
                        uint8_t recv_anc_id = rx_buffer[SENDER_SHORT_ADD_IDX];

                        distance_report[recv_anc_id]  = (int32_t)rx_buffer[RESP_MSG_PREV_DIS_IDX] << 24;
                        distance_report[recv_anc_id] += (int32_t)rx_buffer[RESP_MSG_PREV_DIS_IDX + 1] << 16;
                        distance_report[recv_anc_id] += (int32_t)rx_buffer[RESP_MSG_PREV_DIS_IDX + 2] << 8;
                        distance_report[recv_anc_id] += (int32_t)rx_buffer[RESP_MSG_PREV_DIS_IDX + 3];

                        group_report[recv_anc_id] = rx_buffer[RESP_MSG_GROUP_IDX] & 0x7f;
                    }
                }
            }

            state = STA_SORR_RESP;
            break;
        }

        case STA_WAIT_FINAL:
        {
            if (rx_status == RX_OK)
            {
                rx_status = RX_WAIT;
                state = STA_RECV_FINAL;
            }
            else if ((rx_status == RX_TIMEOUT) || (rx_status == RX_ERROR))
            {
                rx_status = RX_WAIT;
                range_status = RANGE_ERROR;
                uwb_busy = 0;
                state = STA_INIT_POLL_SYNC;
            }

            break;
        }

        case STA_RECV_FINAL:
        {
            if ((rx_buffer[FUNC_CODE_IDX] == FUNC_CODE_FINAL) &&
                (rx_buffer[RANGE_NB_IDX] == range_nb) &&
                (rx_buffer[SENDER_SHORT_ADD_IDX] == recv_tag_id))
            {
                distance_report[anc_id] = prev_range[recv_tag_id].distance;
                group_report[anc_id] = group_id & 0x7f;

                resp_valid = rx_buffer[FINAL_MSG_FINAL_VALID_IDX];

                if (rx_buffer[FINAL_MSG_A0_GROUP_ID_IDX + anc_id * 5] != (group_id & 0x7f))
                {
                    resp_valid = resp_valid & (uint8_t)(~(0x01 << anc_id));
                }

                if ((resp_valid >> anc_id) & 0x01)
                {
                    uint32_t poll_tx_ts;
                    uint32_t resp_rx_ts;
                    uint32_t final_tx_ts;
                    uint32_t poll_rx_ts_32;
                    uint32_t resp_tx_ts_32;
                    uint32_t final_rx_ts_32;
                    double Ra, Rb, Da, Db;
                    int64_t tof_dtu;
                    double tof;

                    resp_tx_ts = get_tx_timestamp_u64();
                    final_rx_ts = get_rx_timestamp_u64();

                    final_msg_get_ts(&rx_buffer[FINAL_MSG_POLL_TX_TS_IDX], &poll_tx_ts);
                    final_msg_get_ts(&rx_buffer[FINAL_MSG_RESP1_RX_TS_IDX + anc_id * (FINAL_MSG_TS_LEN + 1)], &resp_rx_ts);
                    final_msg_get_ts(&rx_buffer[FINAL_MSG_FINAL_TX_TS_IDX], &final_tx_ts);

                    poll_rx_ts_32 = (uint32_t)poll_rx_ts;
                    resp_tx_ts_32 = (uint32_t)resp_tx_ts;
                    final_rx_ts_32 = (uint32_t)final_rx_ts;

                    Ra = (double)(resp_rx_ts - poll_tx_ts);
                    Rb = (double)(final_rx_ts_32 - resp_tx_ts_32);
                    Da = (double)(final_tx_ts - resp_rx_ts);
                    Db = (double)(resp_tx_ts_32 - poll_rx_ts_32);

                    tof_dtu = (int64_t)((Ra * Rb - Da * Db) / (Ra + Rb + Da + Db));

                    tof = (int32)tof_dtu;
                    if (tof > 0x7FFFFFFF)
                    {
                        tof -= 0x80000000;
                    }

                    tof = tof * DWT_TIME_UNITS;
                    distance_now_m = tof * SPEED_OF_LIGHT;
                    distance_now_m = distance_now_m - dwt_getrangebias(inst_ch, (float)distance_now_m, inst_prf);

                    if (distance_now_m > 20000.000)
                    {
                        distance_now_m = -1;
                    }

                    distance_now_m = distance_now_m - (float)distance_offset_cm / 100.0f;

                    prev_range[recv_tag_id].distance = distance_now_m * 1000;
                    prev_range[recv_tag_id].range_nb = range_nb;

                    dwt_rxdiag_t rx_diag;
                    dwt_readdiagnostics(&rx_diag);
                    rx_power = rx_diag.rxPower;
                }
                else
                {
                    prev_range[recv_tag_id].distance = -1;
                }

                range_status = RANGE_TWR_OK;
                led_off(LED2);
                led_off(LED3);
            }

            dwt_forcetrxoff();
            uwb_busy = 0;
            state = STA_INIT_POLL_SYNC;
            break;
        }

        default:
            break;
    }
}

void anc_rx_ok_cb(const dwt_cb_data_t *cb_data)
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

void anc_rx_to_cb(const dwt_cb_data_t *cb_data)
{
    rx_status = RX_TIMEOUT;
    UNUSED(cb_data);
}

void anc_rx_err_cb(const dwt_cb_data_t *cb_data)
{
    rx_status = RX_ERROR;
    UNUSED(cb_data);
}

void anc_tx_conf_cb(const dwt_cb_data_t *cb_data)
{
    tx_status = TX_OK;
    UNUSED(cb_data);
}