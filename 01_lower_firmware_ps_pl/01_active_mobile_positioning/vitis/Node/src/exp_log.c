/* 独占 UART1，显式编码以避免结构填充与旧 boot0 身份追认。 */
#include "exp_log.h"
#include "bs_group.h"
#include "exp_irq.h"
#include "xil_io.h"
#include <stddef.h>
#include <string.h>

#define LOG_RING_SIZE 65536u
#define LOG_RING_MASK (LOG_RING_SIZE - 1u)
#define LOG_MAX_PAYLOAD 256u
#define LOG_TEXT_SIZE 128u
#define LOG_UART_BASE 0xe0001000u
#define LOG_UART_SR (LOG_UART_BASE + 0x2cu)
#define LOG_UART_FIFO (LOG_UART_BASE + 0x30u)
#define LOG_RX_EMPTY 0x02u
#define LOG_TX_FULL 0x10u
#define LOG_PERIOD_US 1000000ull

enum { LOG_MEAS = 1, LOG_SOLVE, LOG_USED_REF, LOG_POS, LOG_STATUS,
       LOG_TEXT, LOG_HELLO, LOG_BOOT_ACK };

volatile uint8_t g_exp_log_enable = EXP_LOG_DEFAULT_ENABLE;
/* 只依赖冷启动 BSS 初始化；exp_log_init 重入绝不清除已分配身份。 */
volatile uint32_t g_boot_id = 0u;

static uint8_t s_ring[LOG_RING_SIZE];
static uint32_t s_head, s_tail, s_used, s_highwater, s_drops;
static uint32_t s_next_seq = 1u;
static uint32_t s_invalid, s_unmatched, s_duplicate;
static uint16_t s_node_addr;
static uint8_t s_initialized, s_hello_sent, s_status_sent;
static uint64_t s_last_hello, s_last_status;
static uint8_t s_text[LOG_TEXT_SIZE];
static uint16_t s_text_len;
static uint32_t s_text_boot;
static char s_rx[32];
static uint8_t s_rx_len, s_rx_discard;

typedef struct {
    uint32_t pos, crc;
    uint16_t total;
} log_writer_t;

/* 以下 writer 辅助函数只在已经保存并屏蔽 IRQ 的临界区内调用。 */
static void put_raw(log_writer_t *w, uint8_t v)
{
    s_ring[w->pos] = v;
    w->pos = (w->pos + 1u) & LOG_RING_MASK;
}

static void put_u8(log_writer_t *w, uint8_t v)
{
    unsigned int bit;
    put_raw(w, v);
    w->crc ^= v;
    for (bit = 0; bit < 8u; ++bit)
        w->crc = (w->crc >> 1) ^ ((0u - (w->crc & 1u)) & 0xedb88320u);
}

static void put_u16(log_writer_t *w, uint16_t v)
{
    put_u8(w, (uint8_t)v);
    put_u8(w, (uint8_t)(v >> 8));
}

static void put_u32(log_writer_t *w, uint32_t v)
{
    put_u16(w, (uint16_t)v);
    put_u16(w, (uint16_t)(v >> 16));
}

static void put_u64(log_writer_t *w, uint64_t v)
{
    put_u32(w, (uint32_t)v);
    put_u32(w, (uint32_t)(v >> 32));
}

/* memcpy 只提取单个浮点的位模式，绝不传输结构体的填充/本机布局。 */
static void put_f32(log_writer_t *w, float v)
{
    uint32_t bits;
    typedef char float_must_be_32_bits[(sizeof(float) == 4u) ? 1 : -1];
    (void)sizeof(float_must_be_32_bits);
    memcpy(&bits, &v, sizeof(bits));
    put_u32(w, bits);
}

/* 丢新也消耗序号，方便 PC 观察缺口；空间不足时一个字节都不发布。 */
static int begin_record(log_writer_t *w, uint8_t type, uint16_t len,
                        uint32_t boot)
{
    uint32_t seq = s_next_seq++;
    if (len > LOG_MAX_PAYLOAD || LOG_RING_SIZE - s_used < (uint32_t)len + 20u) {
        if (s_drops != UINT32_MAX)
            ++s_drops;
        return 0;
    }
    w->pos = s_head;
    w->crc = 0xffffffffu;
    w->total = (uint16_t)(len + 20u);
    put_u8(w, 'E'); put_u8(w, 'X'); put_u8(w, 'L'); put_u8(w, '1');
    put_u8(w, EXP_LOG_SCHEMA_VER);
    put_u8(w, type);
    put_u16(w, len);
    put_u32(w, seq);
    put_u32(w, boot);
    return 1;
}

/* CRC 完成后才推进公开 head/used；消费者永远看不到半帧。 */
static void end_record(log_writer_t *w)
{
    uint32_t crc = w->crc ^ 0xffffffffu;
    put_raw(w, (uint8_t)crc);
    put_raw(w, (uint8_t)(crc >> 8));
    put_raw(w, (uint8_t)(crc >> 16));
    put_raw(w, (uint8_t)(crc >> 24));
    s_head = w->pos;
    s_used += w->total;
    if (s_used > s_highwater)
        s_highwater = s_used;
}

/* 配置快照是本实验约定值，不读取/改变求解器：u32,f32,i32,f32,u16,u16。 */
static void put_config(log_writer_t *w)
{
    put_u32(w, EXP_CONFIG_VER);
    put_f32(w, 100.0f); /* sUS，USED_REF 的 scale 同口径。 */
    put_u32(w, 1u);    /* stopQ12，有符号 Q12 整数阈值。 */
    put_f32(w, 0.0f);  /* Ztag，米。 */
    put_u16(w, 30u);   /* window，帧。 */
    put_u16(w, 10u);   /* maxiter。 */
}

/* 重复初始化无副作用：不丢队列、不重置开关、不重置已分配 boot_id。 */
void exp_log_init(uint16_t node_addr)
{
    uint32_t irq = exp_irq_save();
    if (!s_initialized) {
        s_node_addr = node_addr;
        s_initialized = 1u;
    }
    exp_irq_restore(irq);
}

/* MEAS: u32 boot,u32 meas,u8 slot,u16 addr,i8 idx,u64*2,f32*5,u8*3 =51B。 */
void exp_log_meas(const exp_meas_record_t *r)
{
    log_writer_t w;
    uint32_t irq = exp_irq_save();
    if (s_initialized && g_exp_log_enable && r &&
        begin_record(&w, LOG_MEAS, 51u, r->boot_id)) {
        put_u32(&w, r->boot_id); put_u32(&w, r->meas_id);
        put_u8(&w, r->slot_id); put_u16(&w, r->bs_addr);
        put_u8(&w, (uint8_t)r->bs_idx);
        put_u64(&w, r->isr_ts_us); put_u64(&w, r->proc_ts_us);
        put_f32(&w, r->tof_ms); put_f32(&w, r->sound_speed_mps);
        put_f32(&w, r->d3d_m); put_f32(&w, r->dxy_m); put_f32(&w, r->z_tag_m);
        put_u8(&w, r->status_code); put_u8(&w, r->tof_valid);
        put_u8(&w, r->hdist_valid);
        end_record(&w);
    }
    exp_irq_restore(irq);
}

/* SOLVE 按 exp_solve_record_t 字段顺序编码，无结构体填充，共32B。 */
void exp_log_solve(const exp_solve_record_t *r)
{
    log_writer_t w;
    uint32_t irq = exp_irq_save();
    if (s_initialized && g_exp_log_enable && r &&
        begin_record(&w, LOG_SOLVE, 32u, g_boot_id)) {
        put_u32(&w, r->solve_id); put_u64(&w, r->solve_ts_us);
        put_u32(&w, r->win_rev); put_u8(&w, r->win_imu_count);
        put_u16(&w, r->win_us_valid_cnt); put_u16(&w, r->win_uwb_valid_cnt);
        put_u8(&w, r->active_us_mask); put_u8(&w, r->success);
        put_u8(&w, r->reason_code); put_u32(&w, r->pl_status_raw);
        put_u32(&w, r->config_ver);
        end_record(&w);
    }
    exp_irq_restore(irq);
}

/* 独立保存测量 boot，避免握手过渡期给旧测量补身份。 */
void exp_log_used_ref(const exp_used_ref_t *r)
{
    log_writer_t w;
    uint32_t irq = exp_irq_save();
    if (s_initialized && g_exp_log_enable && r &&
        begin_record(&w, LOG_USED_REF, 72u, g_boot_id)) {
        put_u32(&w, r->solve_id); put_u16(&w, r->ref_index);
        put_u16(&w, r->ref_count); put_u32(&w, r->frame_idx);
        put_u8(&w, r->window_idx); put_u8(&w, r->bs_idx);
        put_u32(&w, r->meas_boot_id); put_u32(&w, r->meas_id);
        put_f32(&w, r->dxy_m);
        put_u64(&w, r->us_ts_us); put_u64(&w, r->isr_ts_us);
        put_u64(&w, r->imu_ts_us); put_f32(&w, r->imu_source_ts_s);
        put_u32(&w, (uint32_t)r->dxy_q12); put_u32(&w, (uint32_t)r->rel_q12);
        put_f32(&w, 1.0f); put_f32(&w, 100.0f);
        put_u8(&w, 0u); /* ACTIVE */
        put_u8(&w, 0u); /* NONE */
        end_record(&w);
    }
    exp_irq_restore(irq);
}

/* POS 按头文件字段顺序，共22B；不因是否有效而自行过滤结果。 */
void exp_log_pos(const exp_pos_record_t *r)
{
    log_writer_t w;
    uint32_t irq = exp_irq_save();
    if (s_initialized && g_exp_log_enable && r &&
        begin_record(&w, LOG_POS, 22u, g_boot_id)) {
        put_u32(&w, r->solve_id); put_u64(&w, r->pos_ts_us);
        put_f32(&w, r->x_m); put_f32(&w, r->y_m);
        put_u8(&w, r->output_valid); put_u8(&w, r->output_type);
        end_record(&w);
    }
    exp_irq_restore(irq);
}

/* 即使日志关闭也维护诊断快照，避免 enable 改变主逻辑/统计口径。 */
void exp_log_set_slot_counters(uint32_t invalid, uint32_t unmatched,
                               uint32_t duplicate)
{
    uint32_t irq = exp_irq_save();
    s_invalid = invalid; s_unmatched = unmatched; s_duplicate = duplicate;
    exp_irq_restore(irq);
}

uint32_t exp_log_drop_count(void)
{
    uint32_t irq = exp_irq_save();
    uint32_t value = s_drops;
    exp_irq_restore(irq);
    return value;
}

uint32_t exp_log_high_water(void)
{
    uint32_t irq = exp_irq_save();
    uint32_t value = s_highwater;
    exp_irq_restore(irq);
    return value;
}

/* 调用者已屏蔽 IRQ；关闭时丢弃尚未成帧的文本，不创建新 TEXT。 */
static void flush_text(void)
{
    log_writer_t w;
    uint16_t i;
    if (s_text_len && g_exp_log_enable &&
        begin_record(&w, LOG_TEXT, s_text_len, s_text_boot)) {
        for (i = 0; i < s_text_len; ++i)
            put_u8(&w, s_text[i]);
        end_record(&w);
    }
    s_text_len = 0u;
}

/* 覆盖 BSP stdout，避免裸文本混入二进制流。 */
void outbyte(char c)
{
    uint32_t irq = exp_irq_save();
    if (s_initialized && g_exp_log_enable) {
        if (!s_text_len)
            s_text_boot = g_boot_id;
        s_text[s_text_len++] = (uint8_t)c;
        if (c == '\n' || s_text_len == LOG_TEXT_SIZE)
            flush_text();
    } else {
        s_text_len = 0u;
    }
    exp_irq_restore(irq);
}

/* 只接受完整十进制非零 uint32，拒绝符号、尾垃圾、溢出和运行中换身份。 */
static void handle_command(void)
{
    uint32_t irq = exp_irq_save();
    if (strcmp(s_rx, "EXP_LOG 0") == 0) {
        g_exp_log_enable = 0u;
        s_text_len = 0u;
    } else if (strcmp(s_rx, "EXP_LOG 1") == 0) {
        g_exp_log_enable = 1u;
    } else if (strncmp(s_rx, "EXP_BOOT ", 9u) == 0) {
        const char *p = s_rx + 9;
        uint32_t id = 0u;
        int valid = (*p != '\0');
        for (; *p && valid; ++p) {
            uint32_t digit = (uint32_t)(unsigned char)*p - (uint32_t)'0';
            if (digit > 9u || id > (UINT32_MAX - digit) / 10u)
                valid = 0;
            else
                id = id * 10u + digit;
        }
        if (valid && id && (!g_boot_id || g_boot_id == id)) {
            log_writer_t w;
            /* 已收集文本属于当时的身份，先封包，不能事后改成新 boot。 */
            flush_text();
            g_boot_id = id;
            if (begin_record(&w, LOG_BOOT_ACK, 4u, id)) {
                put_u32(&w, id);
                end_record(&w);
            }
        }
    }
    exp_irq_restore(irq);
}

/* RX 最多32字节/次；过长、内嵌 NUL、非 ASCII 行整体丢弃至 LF。 */
static void poll_rx(void)
{
    unsigned int n;
    for (n = 0; n < 32u; ++n) {
        uint8_t c;
        if (Xil_In32(LOG_UART_SR) & LOG_RX_EMPTY)
            break;
        c = (uint8_t)Xil_In32(LOG_UART_FIFO);
        if (c == '\n') {
            if (!s_rx_discard) {
                if (s_rx_len && s_rx[s_rx_len - 1u] == '\r')
                    --s_rx_len;
                s_rx[s_rx_len] = '\0';
                handle_command();
            }
            s_rx_len = 0u;
            s_rx_discard = 0u;
        } else if (!s_rx_discard) {
            if ((c < 32u && c != '\r') || c > 126u ||
                s_rx_len >= sizeof(s_rx) - 1u)
                s_rx_discard = 1u;
            else
                s_rx[s_rx_len++] = (char)c;
        }
    }
}

/* 非阻塞主循环服务。now_us 为单调运行时间；时钟回退时立即重发快照。 */
void exp_log_poll(uint64_t now_us)
{
    unsigned int n;
    log_writer_t w;
    uint32_t irq = exp_irq_save();
    int initialized = s_initialized;
    exp_irq_restore(irq);
    if (!initialized)
        return;
    poll_rx();
    irq = exp_irq_save();
    flush_text();
    if (!g_boot_id && (!s_hello_sent || now_us < s_last_hello ||
                      now_us - s_last_hello >= LOG_PERIOD_US)) {
        s_last_hello = now_us;
        s_hello_sent = 1u;
        /* HELLO: u16 node,u64 uptime,u8 ready,u8 enable,配置20B =32B。 */
        if (begin_record(&w, LOG_HELLO, 32u, g_boot_id)) {
            put_u16(&w, s_node_addr); put_u64(&w, now_us);
            put_u8(&w, (uint8_t)(g_boot_id != 0u));
            put_u8(&w, (uint8_t)(g_exp_log_enable != 0u));
            put_config(&w);
            end_record(&w);
        }
    }
    if (!s_status_sent || now_us < s_last_status ||
        now_us - s_last_status >= LOG_PERIOD_US) {
        s_last_status = now_us;
        s_status_sent = 1u;
        if (begin_record(&w, LOG_STATUS, 60u, g_boot_id)) {
            put_u64(&w, now_us);
            put_u32(&w, s_drops); put_u32(&w, s_highwater);
            put_u32(&w, s_used); put_u32(&w, s_invalid);
            put_u32(&w, s_unmatched); put_u32(&w, s_duplicate);
            put_u8(&w, (uint8_t)(g_exp_log_enable != 0u));
            put_u8(&w, (uint8_t)(g_boot_id != 0u));
            put_u16(&w, s_node_addr);
            put_config(&w);
            put_u32(&w, bs_group_duplicate_config_count());
            end_record(&w);
        }
    }
    exp_irq_restore(irq);
    /* 逐字节恢复 IRQ，避免64字节预算变成长临界区。 */
    for (n = 0; n < 64u; ++n) {
        int sent = 0;
        irq = exp_irq_save();
        if (s_used && !(Xil_In32(LOG_UART_SR) & LOG_TX_FULL)) {
            Xil_Out32(LOG_UART_FIFO, s_ring[s_tail]);
            s_tail = (s_tail + 1u) & LOG_RING_MASK;
            --s_used;
            sent = 1;
        }
        exp_irq_restore(irq);
        if (!sent)
            break;
    }
}
