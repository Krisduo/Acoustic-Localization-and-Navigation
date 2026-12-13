#ifndef UARTLITE_RINGBUF_H
#define UARTLITE_RINGBUF_H

#ifdef __cplusplus
extern "C" {
#endif

#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>

#ifndef TX_BUF_SZ
#define TX_BUF_SZ 8192u
#endif

#define TX_MASK   (TX_BUF_SZ - 1u)

#if defined(__STDC_VERSION__) && (__STDC_VERSION__ >= 201112L)
_Static_assert((TX_BUF_SZ & (TX_BUF_SZ - 1u)) == 0u, "TX_BUF_SZ must be power of two");
#endif

typedef struct {
    uint8_t buf[TX_BUF_SZ];
    volatile uint16_t head; // producer 写（UART0 ISR 或 main）
    volatile uint16_t tail; // consumer 写（UART1 TX ISR）
} txrb_t;

/* 两个队列：fwd 由 UART0 ISR 生产；pri 由 main 生产；两者都由 UART1 TX ISR 消费 */
extern txrb_t g_tx_fwd;
extern txrb_t g_tx_pri;

static inline void txrb_init(txrb_t *rb) { rb->head = rb->tail = 0; }

static inline bool txrb_empty(const txrb_t *rb)
{
    return rb->head == rb->tail;
}

static inline bool txrb_push(txrb_t *rb, uint8_t c)
{
    uint16_t next = (uint16_t)((rb->head + 1u) & TX_MASK);
    if (next == rb->tail) return false;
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

#ifdef __cplusplus
}
#endif
#endif /* UARTLITE_RINGBUF_H */
