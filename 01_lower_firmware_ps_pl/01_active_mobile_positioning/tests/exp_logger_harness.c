/* 每个场景独立进程模拟冷启动，stdout 仅输出 UART 二进制。 */
#include "exp_log.h"
#include "exp_irq.h"
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

void outbyte(char c);

uint32_t bs_group_duplicate_config_count(void) { return 44u; }

static uint8_t tx[500000], rx[8192];
static unsigned int tx_len, rx_head, rx_tail, rx_reads, tx_writes;
static unsigned int irq_enables, irq_disables, register_reads;
static int tx_credit = -1, inject_nested, nested_active;
static uint32_t irq_state;
static int tx_checked, rx_checked;

uint32_t mock_mfcpsr(void) { return irq_state; }

/* 在屏蔽 IRQ 的内部再调用 logger，核验嵌套临界区不会提前开 IRQ。 */
void mock_disable(void)
{
    irq_state |= XIL_EXCEPTION_IRQ;
    ++irq_disables;
    if (inject_nested && !nested_active) {
        nested_active = 1;
        (void)exp_log_drop_count();
        assert(irq_state & XIL_EXCEPTION_IRQ);
        nested_active = 0;
    }
}

void mock_enable(void)
{
    assert(irq_state & XIL_EXCEPTION_IRQ);
    irq_state &= ~XIL_EXCEPTION_IRQ;
    ++irq_enables;
}

/* 拒绝访问非 UART1 地址；每次 FIFO 读写都必须紧随成功的状态检查。 */
uint32_t Xil_In32(uintptr_t address)
{
    ++register_reads;
    if (address == 0xe000102cu) {
        tx_checked = (tx_credit != 0);
        rx_checked = (rx_head != rx_tail);
        return (tx_credit == 0 ? 0x10u : 0u) | (rx_head == rx_tail ? 0x02u : 0u);
    }
    assert(address == 0xe0001030u);
    assert(rx_checked && rx_tail < rx_head);
    rx_checked = 0;
    ++rx_reads;
    return rx[rx_tail++];
}

void Xil_Out32(uintptr_t address, uint32_t value)
{
    assert(address == 0xe0001030u);
    assert(tx_checked && tx_credit != 0);
    assert(value <= 255u);
    assert(tx_len < sizeof(tx));
    tx_checked = 0;
    tx[tx_len++] = (uint8_t)value;
    ++tx_writes;
    if (tx_credit > 0)
        --tx_credit;
}

/* 包围每一次 poll：测试32 RX/64 TX预算、IRQ状态守恒及有界寄存器访问。 */
static void poll_checked(uint64_t now)
{
    unsigned int before_rx = rx_reads, before_tx = tx_writes;
    unsigned int before_registers = register_reads;
    uint32_t before_irq = irq_state;
    exp_log_poll(now);
    assert(rx_reads - before_rx <= 32u);
    assert(tx_writes - before_tx <= 64u);
    assert(register_reads - before_registers <= 130u);
    assert(irq_state == before_irq);
}

static void drain(uint64_t now)
{
    unsigned int i;
    tx_credit = -1;
    for (i = 0; i < 1100u; ++i)
        poll_checked(now);
}

static void feed_bytes(const void *bytes, size_t count, uint64_t now)
{
    assert(rx_head + count <= sizeof(rx));
    memcpy(rx + rx_head, bytes, count);
    rx_head += (unsigned int)count;
    while (rx_tail < rx_head)
        poll_checked(now);
}

static void command(const char *text, uint64_t now)
{
    feed_bytes(text, strlen(text), now);
}

static exp_meas_record_t measurement(void)
{
    exp_meas_record_t r = {0};
    r.boot_id = 0u; r.meas_id = 0x12345678u; r.slot_id = 3u;
    r.bs_addr = 0xabcdu; r.bs_idx = -1;
    r.isr_ts_us = 0x0102030405060708ull; r.proc_ts_us = 0x1122334455667788ull;
    r.tof_ms = 1.25f; r.sound_speed_mps = 343.0f; r.d3d_m = 2.5f;
    r.dxy_m = -2.25f; r.z_tag_m = 0.5f;
    r.status_code = 2u; r.tof_valid = 0u; r.hdist_valid = 1u;
    return r;
}

/* 黄金协议样本，涵盖全部 API 与配置、非对齐字段、旧身份和两行 USED_REF。 */
static void schema_case(void)
{
    exp_meas_record_t meas = measurement(), original = meas;
    exp_solve_record_t solve = {9u, 0x123456789abcdef0ull, 123u, 30u, 257u,
                               258u, 0x81u, 1u, 2u, 0x89abcdefu, 0x10001u};
    exp_used_ref_t ref = {9u, 0u, 2u, 0x10203040u, 29u, 7u, 0u, 0x12345678u,
                         -2.25f, 11u, 12u, 13u, 0.125f, -9216, 4096};
    exp_pos_record_t pos = {9u, 0x1122334455667788ull, 1.5f, -2.75f, 1u, 0u};
    outbyte('x'); /* 初始化前旧 stdout 丢弃，且不能触碰 UART。 */
    exp_log_meas(&meas);
    poll_checked(0u);
    assert(!register_reads && !tx_len && !exp_log_high_water());
    exp_log_init(0xbeefu);
    exp_log_set_slot_counters(11u, 22u, 33u);
    drain(0u);
    exp_log_meas(&meas);
    outbyte('L'); /* 握手前的半行也必须保持 boot0。 */
    command("EXP_BOOT 42\n", 0u);
    assert(g_boot_id == 42u);
    exp_log_init(0xcafeu); /* 幂等，不改身份/节点地址。 */
    exp_log_meas(&meas); /* 处理延迟的测量仍用 record.boot_id=0。 */
    exp_log_solve(&solve);
    exp_log_used_ref(&ref);
    ref.ref_index = 1u;
    ref.meas_boot_id = 41u;
    exp_log_used_ref(&ref);
    exp_log_pos(&pos);
    outbyte('o'); outbyte('k'); outbyte('\n');
    exp_log_meas(NULL); exp_log_solve(NULL); exp_log_used_ref(NULL); exp_log_pos(NULL);
    assert(memcmp(&meas, &original, sizeof(meas)) == 0);
    drain(0u);
    command("EXP_LOG 0\n", 0u);
    exp_log_meas(&meas); exp_log_solve(&solve); exp_log_used_ref(&ref); exp_log_pos(&pos);
    outbyte('n'); outbyte('\n');
    drain(1000000u);
    assert(!exp_log_drop_count());
}

/* 即使 enable=0 仍 HELLO/ACK/STATUS；拒绝零、溢出、换 ID 和破损行。 */
static void handshake_case(void)
{
    exp_meas_record_t meas = measurement();
    g_exp_log_enable = 0u;
    exp_log_init(0xbeefu);
    drain(0u);
    drain(999999u);
    drain(1000000u);
    command("EXP_BOOT 0\nEXP_BOOT 4294967296\nEXP_BOOT -1\nEXP_BOOT 1x\n", 1000000u);
    feed_bytes("EXP_BOOT 42\0\n", 13u, 1000000u);
    command("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaEXP_BOOT 42\n", 1000000u);
    command("EXP_BOOT 4\r2\nEXP_LOG 1x\n", 1000000u);
    assert(!g_boot_id && !g_exp_log_enable);
    command("EXP_BO", 1000000u);
    assert(!g_boot_id);
    command("OT 42\r\n", 1000000u);
    assert(g_boot_id == 42u && !g_exp_log_enable);
    command("EXP_BOOT 42\nEXP_BOOT 43\n", 1000000u);
    assert(g_boot_id == 42u);
    exp_log_init(0xbeefu);
    assert(g_boot_id == 42u && !g_exp_log_enable);
    drain(2000000u);
    exp_log_meas(&meas); outbyte('n'); outbyte('\n');
    command("EXP_LOG 1\n", 2000000u);
    assert(g_exp_log_enable);
    meas.boot_id = g_boot_id;
    exp_log_meas(&meas);
    outbyte('y'); outbyte('\n');
    outbyte('d'); /* disable 丢弃未封包尾巴，不生成 TEXT。 */
    command("EXP_LOG 0\n", 2000000u);
    assert(!g_exp_log_enable);
    exp_log_meas(&meas); outbyte('n'); outbyte('\n');
    drain(3000000u);
}

/* 环只接纳923条71B帧=65533B，其余77条整帧丢新，禁用后照常排空。 */
static void overflow_case(void)
{
    unsigned int i, before;
    exp_meas_record_t meas = measurement();
    exp_log_init(0xbeefu);
    drain(0u);
    tx_credit = 0;
    for (i = 0; i < 1000u; ++i)
        exp_log_meas(&meas);
    assert(exp_log_drop_count() == 77u);
    assert(exp_log_high_water() == 65533u);
    before = tx_len;
    poll_checked(0u);
    assert(tx_len == before);
    command("EXP_LOG 0\n", 0u);
    assert(!g_exp_log_enable);
    tx_credit = 7;
    poll_checked(0u);
    assert(tx_len == before + 7u && tx_credit == 0);
    poll_checked(0u);
    assert(tx_len == before + 7u);
    drain(0u);
    command("EXP_LOG 1\n", 0u);
    meas.meas_id = 99u;
    exp_log_meas(&meas);
    drain(0u);
    assert(exp_log_drop_count() == 77u);
    drain(1000000u); /* STATUS 公开满队列丢新计数和高水位。 */
}

/* 真正用到环的全部65536字节：1024个64B TEXT，而不是少一格哨兵环。 */
static void exact_full_case(void)
{
    unsigned int i, j;
    exp_log_init(0xbeefu);
    drain(0u);
    for (i = 0; i < 1024u; ++i) {
        for (j = 0; j < 43u; ++j)
            outbyte('t');
        outbyte('\n');
    }
    assert(exp_log_high_water() == 65536u);
    assert(!exp_log_drop_count());
    outbyte('\n');
    assert(exp_log_drop_count() == 1u);
    drain(0u);
    outbyte('\n');
    drain(0u);
}

/* 128B分块与poll短尾块，不包含任何裸 stdout 字节。 */
static void text_case(void)
{
    unsigned int i;
    exp_log_init(0xbeefu);
    drain(0u);
    for (i = 0; i < 300u; ++i)
        outbyte('a');
    outbyte('\n');
    outbyte('z');
    drain(0u);
}

/* 调用方本就关闭 IRQ 时绝不能开启；覆盖真正 exp_irq.h 的嵌套保存恢复。 */
static void irq_case(void)
{
    unsigned int before;
    uint32_t outer, inner;
    exp_meas_record_t meas = measurement();
    exp_log_init(0xbeefu);
    inject_nested = 1;
    outer = exp_irq_save();
    inner = exp_irq_save();
    exp_irq_restore(inner);
    assert(irq_state & XIL_EXCEPTION_IRQ);
    before = irq_enables;
    exp_log_meas(&meas);
    exp_log_set_slot_counters(1u, 2u, 3u);
    outbyte('i'); outbyte('\n');
    assert(exp_log_high_water() > 0u);
    assert(exp_log_drop_count() == 0u);
    poll_checked(0u);
    assert(irq_enables == before);
    exp_irq_restore(outer);
    assert(!(irq_state & XIL_EXCEPTION_IRQ));
    drain(0u);
    assert(irq_disables > irq_enables);
}

int main(int argc, char **argv)
{
    assert(argc == 2);
    if (strcmp(argv[1], "schema") == 0) schema_case();
    else if (strcmp(argv[1], "handshake") == 0) handshake_case();
    else if (strcmp(argv[1], "overflow") == 0) overflow_case();
    else if (strcmp(argv[1], "full") == 0) exact_full_case();
    else if (strcmp(argv[1], "text") == 0) text_case();
    else if (strcmp(argv[1], "irq") == 0) irq_case();
    else if (strcmp(argv[1], "maxid") == 0) {
        exp_log_init(0xbeefu);
        command("EXP_BOOT 4294967295\n", 0u);
        assert(g_boot_id == UINT32_MAX);
        command("EXP_BOOT 4294967296\nEXP_BOOT 1\n", 0u);
        assert(g_boot_id == UINT32_MAX);
        drain(0u);
    } else assert(0);
    assert(fwrite(tx, 1u, tx_len, stdout) == tx_len);
    return 0;
}
