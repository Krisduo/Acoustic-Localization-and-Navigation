#include "../inc/uartlite_pl_intr.h"
#include <xstatus.h>
#include <stdio.h>
#include "../inc/imu_csv.h"

XUartLite UartLiteInst;
XUartLite UartLiteInst1;

/* ================== TX Ring Buffer(两个队列) ================== */
#define TX_BUF_SZ 8192u
#define TX_MASK   (TX_BUF_SZ - 1u)

typedef struct {
    uint8_t buf[TX_BUF_SZ];
    volatile uint16_t head; // producer 写
    volatile uint16_t tail; // consumer 写
} txrb_t;

/* 两个队列:避免多生产者写同一个 head */
static txrb_t g_tx_fwd;  // producer: UART0 ISR
static txrb_t g_tx_pri;  // MODIFIED: length-prefixed packets, producer: main
static txrb_t g_tx_wave; // NEW: length-prefixed low-priority packets, producer: main

volatile uint32_t fwd_drop_cnt = 0;
volatile uint32_t pri_drop_cnt = 0;
volatile uint32_t wave_drop_cnt = 0; // NEW

volatile uint32_t uart0_overrun_cnt = 0;
static volatile uint8_t g_tx_filling = 0;
static volatile uint8_t g_tx_refill_req = 0;

static inline void txrb_init(txrb_t *rb) { rb->head = rb->tail = 0; }
static inline bool txrb_empty(const txrb_t *rb) { return rb->head == rb->tail; }

static inline bool txrb_push(txrb_t *rb, uint8_t c)
{
    uint16_t next = (uint16_t)((rb->head + 1u) & TX_MASK);
    if (next == rb->tail) return false; // full
    rb->buf[rb->head] = c;
    rb->head = next;
    return true;
}

static inline bool txrb_pop(txrb_t *rb, uint8_t *out)
{
    if (rb->head == rb->tail) return false;
    *out = rb->buf[rb->tail];
    rb->tail = (uint16_t)((rb->tail + 1u) & TX_MASK);
    return true;
}

/* NEW: publish head only after the whole record is copied.  This keeps the
 * UART ISR from observing a half-written packet. */
static uint16_t txrb_free(const txrb_t *rb)
{
    return (uint16_t)((rb->tail - rb->head - 1u) & TX_MASK);
}

static bool txrb_push_packet(txrb_t *rb, const uint8_t *data, uint16_t len)
{
    if (!data || len == 0u || len > (TX_BUF_SZ - 3u) || txrb_free(rb) < len + 2u)
        return false;
    uint16_t head = rb->head;
    rb->buf[head] = (uint8_t)(len & 0xffu);
    head = (uint16_t)((head + 1u) & TX_MASK);
    rb->buf[head] = (uint8_t)(len >> 8);
    head = (uint16_t)((head + 1u) & TX_MASK);
    for (uint16_t i = 0; i < len; ++i) {
        rb->buf[head] = data[i];
        head = (uint16_t)((head + 1u) & TX_MASK);
    }
    rb->head = head;
    return true;
}

static bool txrb_begin_packet(txrb_t *rb, uint16_t *remaining)
{
    uint8_t lo, hi;
    if (!txrb_pop(rb, &lo) || !txrb_pop(rb, &hi)) return false;
    *remaining = (uint16_t)lo | ((uint16_t)hi << 8);
    return *remaining != 0u;
}

/* ================== UART1 TX 发送:只在 '\n' 边界插入 pri ================== */
static volatile uint8_t g_last_fwd = '\n';   // 最近send的转发字节
static txrb_t *g_active_packet = NULL;        // NEW
static uint16_t g_active_remaining = 0u;      // NEW

static void uart1_tx_fill(void)
{
    if (g_tx_filling) {
        g_tx_refill_req = 1;   // 有人请求再次填充
        return;
    }

    g_tx_filling = 1;

    do {
        g_tx_refill_req = 0;

        uint8_t c;
        while (!XUartLite_IsTransmitFull(U1_BASE)) {
            /* MODIFIED: finish a packet once started, so binary framing/CRC is
             * never corrupted.  The configured packet is <=252 bytes. */
            if (g_active_remaining != 0u) {
                if (txrb_pop(g_active_packet, &c)) {
                    XUartLite_SendByte(U1_BASE, c);
                    if (--g_active_remaining == 0u) g_active_packet = NULL;
                }
                continue;
            }

            if (g_last_fwd == '\n' && !txrb_empty(&g_tx_pri)) {
                if (txrb_begin_packet(&g_tx_pri, &g_active_remaining)) {
                    g_active_packet = &g_tx_pri;
                    continue;
                }
            }

            if (txrb_pop(&g_tx_fwd, &c)) {
                XUartLite_SendByte(U1_BASE, c);
                g_last_fwd = c;
                continue;
            }

            /* NEW: waveform uses UART only when ranging/forward traffic is
             * empty.  Preemption is at the next bounded packet boundary. */
            if (g_last_fwd == '\n' && !txrb_empty(&g_tx_wave)) {
                if (txrb_begin_packet(&g_tx_wave, &g_active_remaining)) {
                    g_active_packet = &g_tx_wave;
                    continue;
                }
            }

            break;
        }

    } while (g_tx_refill_req);

    g_tx_filling = 0;
}

/* kick:队列从空->非空时调用,启动 TX(会 enable 中断 + 填 FIFO) */
void uart1_tx_kick(void)
{
    XUartLite_EnableInterrupt(&UartLiteInst1);
    uart1_tx_fill();
}

/* ================== UART0 RX ISR:读空 FIFO -> push 转发队列 -> kick ================== */
void Uart0_RxIsr(void *Ref)
{
    (void)Ref;

    static char line_buf[256];   // 用于 PS UART 一行打印
    static int idx = 0;

    while (!XUartLite_IsReceiveEmpty(U0_BASE)) {
        uint8_t c = XUartLite_RecvByte(U0_BASE);
        if (!txrb_push(&g_tx_fwd, c)) {
            fwd_drop_cnt++;
        }
        //ps uart打印
        if (idx < sizeof(line_buf) - 1) {
            line_buf[idx++] = (char)c;
        }

        if (c == '\n' || c == '\r' || idx >= sizeof(line_buf) - 1) {
            line_buf[idx] = '\0';
            // printf("%s", line_buf);   // 输出到 PS UART
            imu_csv_process_line(line_buf);   /* 新增 */
            idx = 0;
        }
    }

    /* 有新数据,确保 UART1 开始/继续发送 */
    uart1_tx_kick();
}

/* ================== UART1 ISR:清 RX(节点) + 填充 TX FIFO ================== */
void Uart1_Isr(void *Ref)
{
    (void)Ref;

    /* UART1 若有 RX 噪声/回环,清掉避免中断风暴 */
    while (!XUartLite_IsReceiveEmpty(U1_BASE)) {
        (void)XUartLite_RecvByte(U1_BASE);
    }

    uart1_tx_fill();
}

/* ================== 对外 API:初始化与中断连接 ================== */
int UartLite_InitBare(XUartLite *InstPtr, uint32_t BaseAddr)
{
    int st = XUartLite_Initialize(InstPtr, BaseAddr);
    if (st != XST_SUCCESS) return XST_FAILURE;

    XUartLite_ResetFifos(InstPtr);

    /* 注意:UART1 的中断默认先关,等有数据再 kick 开启 */
    if (BaseAddr == U1_BASE) {
        XUartLite_DisableInterrupt(InstPtr);
    }

    return XST_SUCCESS;
}

int Uart0_SetupIsr(XScuGic *Intc, u16 IntrId, u8 priority)
{
    int st;

    XScuGic_SetPriorityTriggerType(Intc, IntrId, priority, 0x3);
    st = XScuGic_Connect(Intc, IntrId, (Xil_ExceptionHandler)Uart0_RxIsr, NULL);
    if (st != XST_SUCCESS) return st;

    XUartLite_EnableInterrupt(&UartLiteInst); // 允许 UART0 输出 IRQ
    XScuGic_Enable(Intc, IntrId);
    return XST_SUCCESS;
}

int Uart1_SetupIsr(XScuGic *Intc, u16 IntrId, u8 priority)
{
    int st;

    XScuGic_SetPriorityTriggerType(Intc, IntrId, priority, 0x3);
    st = XScuGic_Connect(Intc, IntrId, (Xil_ExceptionHandler)Uart1_Isr, NULL);
    if (st != XST_SUCCESS) return st;

    /* 注意:UART1 IRQ 会在 kick 时 enable,这里先把 GIC 使能即可 */
    XScuGic_Enable(Intc, IntrId);
    return XST_SUCCESS;
}

/* ================== pri 输出:字符串与 distance ================== */
void uart1_enqueue_pri_str(const char *s)
{
    const char *end = s;
    while (*end) ++end;
    if (!txrb_push_packet(&g_tx_pri, (const uint8_t *)s,
                          (uint16_t)(end - s))) pri_drop_cnt++;
    uart1_tx_kick();
}

int uart1_enqueue_pri_packet(const uint8_t *data, uint16_t len)
{
    if (!txrb_push_packet(&g_tx_pri, data, len)) {
        pri_drop_cnt++;
        return XST_FAILURE;
    }
    uart1_tx_kick();
    return XST_SUCCESS;
}

int uart1_enqueue_wave_packet(const uint8_t *data, uint16_t len)
{
    if (!txrb_push_packet(&g_tx_wave, data, len)) {
        wave_drop_cnt++;
        return XST_FAILURE;
    }
    uart1_tx_kick();
    return XST_SUCCESS;
}

uint16_t uart1_wave_queue_free(void)
{
    return txrb_free(&g_tx_wave);
}

/* 不依赖浮点 snprintf:手写 "$DIST,%.3f\r\n" */
static unsigned u32_to_dec(char *out, uint32_t v)
{
    char tmp[10];
    unsigned i = 0, n = 0;
    if (v == 0) { out[0] = '0'; return 1; }
    while (v && i < sizeof(tmp)) { tmp[i++] = (char)('0' + (v % 10)); v /= 10; }
    while (i) out[n++] = tmp[--i];
    return n;
}

void uart1_print_distance_enqueue(double d)
{
    char buf[64];
    char *p = buf;

    /* 前缀 */
    const char *pre = "$DIST,";
    while (*pre) *p++ = *pre++;

    /* 处理符号 */
    if (d < 0) { *p++ = '-'; d = -d; }

    /* 四舍五入到 3 位小数 */
    uint32_t ip = (uint32_t)d;
    double frac_d = (d - (double)ip) * 1000.0;
    uint32_t fp = (uint32_t)(frac_d + 0.5); // 0.5 for rounding

    if (fp >= 1000) { ip += 1; fp -= 1000; }

    p += u32_to_dec(p, ip);
    *p++ = '.';
    *p++ = (char)('0' + (fp / 100) % 10);
    *p++ = (char)('0' + (fp / 10)  % 10);
    *p++ = (char)('0' + (fp / 1)   % 10);

    *p++ = '\r';
    *p++ = '\n';

    (void)uart1_enqueue_pri_packet((const uint8_t *)buf, (uint16_t)(p - buf));
}

void uart_bridge_init(void)
{
    txrb_init(&g_tx_fwd);
    txrb_init(&g_tx_pri);
    txrb_init(&g_tx_wave); // NEW
    g_last_fwd = '\n';
    g_active_packet = NULL;
    g_active_remaining = 0u;
}

int pl_uart_init(XScuGic *intc)
{
    /* 初始化 UART0/UART1(裸 ISR 模式) */
    if (UartLite_InitBare(&UartLiteInst,  U0_BASE) != XST_SUCCESS) 
        return XST_FAILURE;
    if (UartLite_InitBare(&UartLiteInst1, U1_BASE) != XST_SUCCESS) 
        return XST_FAILURE;

    uart_bridge_init();

    /* 连接 UART0 RX ISR、UART1 TX ISR */
    if (Uart0_SetupIsr(intc, UART0_INT_ID, 0x40) != XST_SUCCESS) 
        return XST_FAILURE;
    if (Uart1_SetupIsr(intc, UART1_INT_ID, 0x48) != XST_SUCCESS) 
        return XST_FAILURE;

    return XST_SUCCESS;
}
