/* Host mocks test the actual PS sources, not ARM timing or PL mathematics. */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "img_opt.h"
#include "sound_speed.h"
#include "bs_group.h"
#include "us_locator.h"
#include "exp_irq.h"
#include "axi_timer.h"
#include "bram.h"

#define CHECK(expr) do { if (!(expr)) { \
    fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__, #expr); \
    exit(1); } } while (0)
#define NEAR(a, b) CHECK(fabsf((a) - (b)) < 0.0001f)
#define ARRAY_LEN(a) (sizeof(a) / sizeof((a)[0]))
#define GOOD_STATUS (IMG_STATUS_VERSION_V1 | IMG_STATUS_EST_VALID | \
                     IMG_STATUS_CONVERGED | (3u << IMG_STATUS_ITER_SHIFT))
#define LOG_CAP 4096u
#define WRITE_CAP 20000u

/* 固定偏移来自硬件接口契约；不引用生产文件内部宏，能发现地址回归。 */
enum { R_CTRL=0, R_STATUS=4, R_MI=0x1c, R_US_SCALE=0x28, R_STOP=0x40,
       R_X=0x90, R_Y=0x94, R_VEL=0x100, R_VVALID=0x200,
       R_US=0x300, R_UVALID=0x500, R_UTIME=0x700, R_UWB=0x900, R_WVALID=0xb00 };
typedef struct { UINTPTR address; u32 value; } MmioWrite;
static MmioWrite writes[WRITE_CAP];
static size_t write_count;
static u32 registers[1024];
static u32 ctrl_sequence[16];
static size_t ctrl_len, ctrl_pos, ctrl_reads, status_reads, estimate_reads;
static u32 mock_status = GOOD_STATUS;
static void (*first_write_hook)(void);
static u32 irq_state = 0x13u;
static unsigned irq_disable_count, irq_enable_count;
static uint64_t now_us = 9000000u;
static BsEntry stations[BS_GROUP_SIZE];
static uint8_t station_count, null_station_mask, current_slot;
static float peak_tof = 10.0f;
static unsigned pcm_read_count;
static exp_meas_record_t meas_logs[LOG_CAP];
static exp_solve_record_t solve_logs[LOG_CAP];
static exp_used_ref_t refs[LOG_CAP];
static size_t meas_count, solve_count, ref_count, log_calls, log_suppressed;
static uint32_t slot_counts[3];
volatile uint8_t g_exp_log_enable = 1;
volatile uint32_t g_boot_id = 0x31415926u;
LoraConfig lora_config = { .address = 0x1000 };
static uint8_t pri_packet[512];
static uint16_t pri_len;
static unsigned pri_count, wave_count;
static struct { uint16_t self, bs; float tof; uint8_t index, mask; } raw_reports[16];
static size_t raw_count;

/* 由生产 main.c 的真实 for 循环生成；只去掉外层调度和硬件启动。 */
void ps_report_latest(void);
void IntrHandler(void);

/* 保存/恢复真实 exp_irq.h 所调用的主机 CPSR，保留除 IRQ 位之外的所有位。 */
u32 mfcpsr(void) { return irq_state; }
void Xil_ExceptionDisable(void) { irq_state |= XIL_EXCEPTION_IRQ; irq_disable_count++; }
void Xil_ExceptionEnable(void) { irq_state &= ~XIL_EXCEPTION_IRQ; irq_enable_count++; }
uint64_t timestamp_now_us(void) { return now_us; }
void xil_printf(const char *format, ...) { (void)format; }
uint8_t bs_group_get_count(void) { return station_count; }
const BsEntry *bs_group_get(uint8_t index)
{
    return index < station_count && !(null_station_mask & (1u << index)) ?
           &stations[index] : NULL;
}
uint8_t slot_ctrl_bs_get_acoustic_slot(void) { return current_slot; }
void XScuGic_SetPriorityTriggerType(XScuGic *p, u32 id, u8 priority, u8 trigger)
{ (void)p; (void)id; (void)priority; (void)trigger; }
int XScuGic_Connect(XScuGic *p, u32 id, Xil_ExceptionHandler handler, void *arg)
{ (void)p; (void)id; (void)handler; (void)arg; return XST_SUCCESS; }
void XScuGic_Enable(XScuGic *p, u32 id) { (void)p; (void)id; }

/* 峰检测不属于本测试；保留真实 bram_read_process 的搬运与身份传递。 */
float calculate_distance(int32_t *pcm, int count, ConfigParams *params)
{
    (void)params;
    CHECK(count == DATA_NUM && pcm[0] == -1 && pcm[count-1] == -1);
    return peak_tof;
}

/* 注入点严格为本次提交第一个 AXI 写；hook 先清空，避免重入再次注入。 */
void Xil_Out32(UINTPTR address, u32 value)
{
    CHECK(address >= IMG_OPT_BASE && address < IMG_OPT_BASE + sizeof(registers));
    CHECK((address & 3u) == 0 && write_count < WRITE_CAP);
    writes[write_count++] = (MmioWrite){address, value};
    registers[(address - IMG_OPT_BASE) / 4] = value;
    if (first_write_hook) {
        void (*hook)(void) = first_write_hook;
        first_write_hook = NULL;
        hook();
    }
}

/* CTRL 是可编程的读序列而不是写回值，允许模拟旧 DONE 延迟清零。 */
u32 Xil_In32(UINTPTR address)
{
    if (address >= XPAR_BRAM_0_BASEADDR + 4 &&
        address <= XPAR_BRAM_0_BASEADDR + DATA_NUM * 4) {
        pcm_read_count++;
        return 0xffffff00u;
    }
    CHECK(address >= IMG_OPT_BASE && address < IMG_OPT_BASE + sizeof(registers));
    switch (address - IMG_OPT_BASE) {
    case R_CTRL:
        ctrl_reads++;
        CHECK(ctrl_len > 0);
        if (ctrl_pos < ctrl_len) return ctrl_sequence[ctrl_pos++];
        return ctrl_sequence[ctrl_len - 1];
    case R_STATUS: status_reads++; return mock_status;
    case R_X: estimate_reads++; return (u32)(int32_t)-8192;
    case R_Y: estimate_reads++; return 12288u;
    default: return registers[(address - IMG_OPT_BASE) / 4];
    }
}

/* logger mock 同时记录调用次数和 enable 后的接受记录；不链接未完成 exp_log.c。 */
static int log_accept(void)
{
    log_calls++;
    if (!g_exp_log_enable) { log_suppressed++; return 0; }
    return 1;
}
void exp_log_meas(const exp_meas_record_t *r)
{ if (log_accept()) { CHECK(meas_count < LOG_CAP); meas_logs[meas_count++] = *r; } }
void exp_log_solve(const exp_solve_record_t *r)
{ if (log_accept()) { CHECK(solve_count < LOG_CAP); solve_logs[solve_count++] = *r; } }
void exp_log_used_ref(const exp_used_ref_t *r)
{ if (log_accept()) { CHECK(ref_count < LOG_CAP); refs[ref_count++] = *r; } }
void exp_log_set_slot_counters(uint32_t a, uint32_t b, uint32_t c)
{ slot_counts[0] = a; slot_counts[1] = b; slot_counts[2] = c; }
int uart1_enqueue_pri_packet(const uint8_t *p, uint16_t len)
{
    CHECK(len <= sizeof(pri_packet));
    memcpy(pri_packet, p, len); pri_len = len; pri_count++;
    return XST_SUCCESS;
}
int uart1_enqueue_wave_packet(const uint8_t *p, uint16_t len)
{ (void)p; (void)len; wave_count++; return XST_SUCCESS; }
int lora_send_raw_tof(uint16_t self, uint16_t bs, float tof, uint8_t index, uint8_t mask)
{
    CHECK(raw_count < ARRAY_LEN(raw_reports));
    raw_reports[raw_count].self = self; raw_reports[raw_count].bs = bs;
    raw_reports[raw_count].tof = tof; raw_reports[raw_count].index = index;
    raw_reports[raw_count++].mask = mask;
    return XST_SUCCESS;
}

/* 清观察结果而不重置生产模块，便于检测被消费版本和下一次提交。 */
static void clear_observation(void)
{
    write_count = meas_count = solve_count = ref_count = 0;
    log_calls = log_suppressed = 0;
    ctrl_pos = ctrl_reads = status_reads = estimate_reads = 0;
    raw_count = 0;
}
static void done_script(const u32 *values, size_t count)
{
    CHECK(count && count <= ARRAY_LEN(ctrl_sequence));
    memcpy(ctrl_sequence, values, count * sizeof(*values));
    ctrl_len = count; ctrl_pos = ctrl_reads = 0;
}
static void ready_pl(void)
{
    const u32 values[] = {0, 0, 2};
    done_script(values, ARRAY_LEN(values)); mock_status = GOOD_STATUS;
}
static u32 reg_value(unsigned offset) { return registers[offset / 4]; }

/* 所有常规场景从禁用、空窗口开始；每个 CLI 用例还拥有独立进程的静态状态。 */
static void setup(void)
{
    first_write_hook = NULL;
    irq_state = 0x13u;
    g_exp_log_enable = 1;
    now_us = 9000000u;
    station_count = BS_GROUP_SIZE; null_station_mask = 0;
    for (uint8_t a = 0; a < BS_GROUP_SIZE; a++)
        stations[a] = (BsEntry){ .addr = (uint16_t)(0x20 + a),
                                .x = (float)a, .y = 2.0f, .z = 0.0f,
                                .acoustic_slot = a };
    sound_speed_init(); us_ls_core_init(); us_locator_init();
    img_opt_init(); ready_pl(); clear_observation();
}

/* 边界夹具以整数米给出独立 Q12 期望，不复刻生产 q16 转换公式。
 * 每帧使用不同的合成 boot ID，专门检验身份来自窗口快照而非当前全局变量；
 * 这不是声称一次真实设备运行会跨 boot 混用窗口。 */
static void add_frame(unsigned n, int with_us)
{
    uint64_t ts = 1000000u + n * 20000u;
    img_opt_update_vel(ts, 0.5f + (float)n, (float)(n + 1), -(float)(n + 1));
    if (with_us)
        img_opt_set_us(n % 4, (float)(n + 2), ts - 10000u,
                       ts - 12000u, g_boot_id + n, 100u + n, 1);
}
static img_opt_result_t submit_expect(img_opt_fail_reason_t reason, unsigned nrefs)
{
    size_t old_solve = solve_count, old_ref = ref_count;
    u32 before_irq = irq_state;
    img_opt_result_t result = img_opt_submit_ex();
    CHECK(irq_state == before_irq);
    CHECK(result.reason == reason && result.output_valid == (reason == OPT_OK));
    CHECK(solve_count == old_solve + 1 && ref_count == old_ref + nrefs);
    const exp_solve_record_t *log = &solve_logs[old_solve];
    CHECK(log->solve_id == result.solve_id && log->solve_ts_us == now_us);
    CHECK(log->success == result.output_valid && log->reason_code == reason);
    CHECK(log->pl_status_raw == result.pl_status_raw && log->config_ver == EXP_CONFIG_VER);
    if (old_solve) CHECK(result.solve_id > solve_logs[old_solve-1].solve_id);
    for (size_t i = old_ref; i < ref_count; i++) {
        CHECK(refs[i].solve_id == result.solve_id);
        CHECK(refs[i].meas_boot_id != 0);
        CHECK(refs[i].ref_index == i - old_ref && refs[i].ref_count == nrefs);
    }
    return result;
}

/* strictslot 无回退：非法、未匹配和重复各自计数，合法匹配不能污染计数。 */
static void test_strictslot(void)
{
    setup();
    uint32_t a0, b0, c0, a, b, c;
    sound_measure_get_map_counts(&a0, &b0, &c0);
    CHECK(sound_measure_get_sender_by_slot(4) == 0);
    CHECK(sound_measure_get_sender_by_slot(255) == 0);
    station_count = 0;
    CHECK(sound_measure_get_sender_by_slot(0) == 0);
    station_count = 2; stations[0].acoustic_slot = 2; stations[1].acoustic_slot = 2;
    CHECK(sound_measure_get_sender_by_slot(0) == 0);
    CHECK(sound_measure_get_sender_by_slot(2) == 0);
    stations[1].addr = stations[0].addr;
    CHECK(sound_measure_get_sender_by_slot(2) == 0); /* 同地址重复仍是歧义 */
    null_station_mask = 2;
    CHECK(sound_measure_get_sender_by_slot(2) == stations[0].addr);
    stations[0].addr = 0;
    CHECK(sound_measure_get_sender_by_slot(2) == 0);
    sound_measure_get_map_counts(&a, &b, &c);
    CHECK(a - a0 == 2 && b - b0 == 3 && c - c0 == 2);
    stations[0].addr = 0x34;
    CHECK(sound_measure_get_sender_by_slot(2) == 0x34);
    sound_measure_get_map_counts(&a, &b, &c);
    CHECK(a - a0 == 2 && b - b0 == 3 && c - c0 == 2);
}

/* 每条路径必须恰好一个 LOG_MEAS，身份/ISR 时间不能被处理时钟覆盖。 */
static exp_meas_record_t measure(uint32_t id, uint16_t addr, float tof, uint8_t status)
{
    /* 身份里的 boot 与当前全局 boot 故意不同，防止日志从全局重建错误身份。 */
    WaveMeasurementIdentity identity = { .boot_id=g_boot_id ^ 0x100u, .measurement_id=id,
        .device_tick_us=8000000u+id, .node_addr=0x1000, .bs_addr=addr, .acoustic_slot=2 };
    exp_meas_record_t r;
    memset(&r, 0xa5, sizeof(r));
    size_t before = meas_count;
    us_locator_on_tof(&identity, tof, 8500000u+id, &r);
    CHECK(meas_count == before + 1);
    CHECK(memcmp(&r, &meas_logs[before], sizeof(r)) == 0);
    CHECK(r.boot_id == identity.boot_id && r.meas_id == id && r.bs_addr == addr);
    CHECK(r.slot_id == 2 && r.isr_ts_us == 8000000u+id && r.proc_ts_us == now_us);
    CHECK(r.status_code == status && r.z_tag_m == Z_TAG);
    if (r.bs_idx >= 0) {
        const us_latest_measurement_t *latest = &g_us_latest[(unsigned)r.bs_idx];
        CHECK(latest->boot_id == r.boot_id && latest->meas_id == id);
        CHECK(latest->rx_ts_us == r.isr_ts_us && latest->bs_addr == addr);
        CHECK(latest->tof_valid == r.tof_valid && latest->hdist_valid == r.hdist_valid);
        CHECK(!latest->reported_flag);
    }
    return r;
}
static void test_meas_paths(void)
{
    setup();
    exp_meas_record_t r = measure(1, 0, 10.0f, EXP_MEAS_INVALID_SLOT_MAP);
    CHECK(r.bs_idx == -1 && r.tof_valid && !r.hdist_valid && isnan(r.d3d_m));
    r = measure(2, 0x777, 10.0f, EXP_MEAS_UNKNOWN_BS);
    CHECK(r.bs_idx == -1 && r.tof_valid && !r.hdist_valid && isnan(r.dxy_m));
    const float bad[] = {NAN, 0.0f, -1.0f, INFINITY};
    for (size_t i = 0; i < ARRAY_LEN(bad); i++) {
        r = measure(3+(uint32_t)i, stations[0].addr, bad[i], EXP_MEAS_NO_PEAK);
        CHECK(!r.tof_valid && !r.hdist_valid && isnan(r.d3d_m));
        ps_report_latest(); CHECK(raw_count == 0);
    }
    r = measure(7, stations[0].addr, 10.0f, EXP_MEAS_OPT_DISABLED);
    CHECK(r.tof_valid && r.hdist_valid && write_count == 0);
    NEAR(r.sound_speed_mps, SOUND_SPEED_DEFAULT); NEAR(r.d3d_m, 3.455f);
    ps_report_latest(); CHECK(raw_count == 0);
    img_opt_enable(); add_frame(0, 0);
    stations[0].z = 10.0f;
    r = measure(8, stations[0].addr, 1.0f, EXP_MEAS_HDIST_INVALID);
    CHECK(r.tof_valid && !r.hdist_valid && r.dxy_m == 0.0f);
    ps_report_latest();
    CHECK(raw_count == 1 && raw_reports[0].mask == 0 && raw_reports[0].index == 0);
    CHECK(raw_reports[0].self == lora_config.address && raw_reports[0].bs == stations[0].addr);
    NEAR(raw_reports[0].tof, 1.0f);
    ps_report_latest(); CHECK(raw_count == 1); /* 同一个 latest 只上报一次 */
    clear_observation(); submit_expect(OPT_FAIL_NO_ANCHOR, 0); CHECK(write_count == 0);
    stations[0].z = 0;
    r = measure(9, stations[0].addr, 10.0f, EXP_MEAS_OK);
    CHECK(r.tof_valid && r.hdist_valid);
    ps_report_latest(); CHECK(raw_count == 1 && raw_reports[0].mask == 1);
    NEAR(raw_reports[0].tof, 10.0f);
    clear_observation(); ready_pl(); submit_expect(OPT_OK, 1);
    CHECK(refs[0].meas_id == 9 && refs[0].isr_ts_us == 8000009u);
    CHECK(refs[0].meas_boot_id == (g_boot_id ^ 0x100u));
    CHECK(refs[0].us_ts_us == 8500009u && refs[0].imu_ts_us == 1000000u);
    NEAR(refs[0].dxy_m, r.dxy_m);
    /* 后续无峰也必须覆盖 latest，而不是重复上报上一次有效 TOF。 */
    measure(10, stations[0].addr, NAN, EXP_MEAS_NO_PEAK);
    ps_report_latest(); CHECK(raw_count == 0 && g_us_latest[0].reported_flag);
}

/* 全部 submit reason，包括 EST_VALID 缺失、旧版本、两个超时等待阶段。 */
static void test_submit_paths(void)
{
    setup();
    img_opt_result_t r = submit_expect(OPT_FAIL_DISABLED, 0);
    CHECK(isnan(r.x) && isnan(r.y) && write_count == 0);
    img_opt_enable(); submit_expect(OPT_FAIL_EMPTY_WIN, 0); CHECK(write_count == 0);
    add_frame(0, 0); submit_expect(OPT_FAIL_NO_ANCHOR, 0); CHECK(write_count == 0);
    img_opt_set_us(0, 2.0f, 990000, 988000, g_boot_id, 100, 1);
    const u32 never_done[] = {0}; done_script(never_done, 1);
    r = submit_expect(OPT_FAIL_PL_TIMEOUT, 1);
    CHECK(ctrl_reads >= 3000000 && estimate_reads == 0 && isnan(r.x));
    ready_pl(); r = submit_expect(OPT_OK, 1); /* 超时不能消费版本 */
    CHECK(r.iter_used == 3); NEAR(r.x, -2.0f); NEAR(r.y, 3.0f);
    clear_observation(); submit_expect(OPT_FAIL_NO_NEW_REV, 0);
    CHECK(write_count == 0 && ctrl_reads == 0);

    const struct { u32 status; img_opt_fail_reason_t reason; } cases[] = {
        {7u, OPT_FAIL_PL_STATUS_UNSUPPORTED},
        {0xa2000700u, OPT_FAIL_PL_STATUS_UNSUPPORTED},
        {GOOD_STATUS | IMG_STATUS_SOLVER_FAIL, OPT_FAIL_PL_NUMERICAL},
        {IMG_STATUS_VERSION_V1 | IMG_STATUS_EST_VALID, OPT_FAIL_NOT_CONVERGED},
        {IMG_STATUS_VERSION_V1 | IMG_STATUS_CONVERGED, OPT_FAIL_PL_NUMERICAL},
        {GOOD_STATUS, OPT_OK},
    };
    for (size_t i = 0; i < ARRAY_LEN(cases); i++) {
        img_opt_enable(); add_frame(0, 1); clear_observation(); ready_pl();
        mock_status = cases[i].status;
        r = submit_expect(cases[i].reason, 1);
        CHECK(r.pl_status_raw == cases[i].status && estimate_reads == 2);
        if (i == 0) CHECK(r.iter_used == 7);
        CHECK(solve_logs[0].win_imu_count == 1 && solve_logs[0].win_us_valid_cnt == 1);
        clear_observation(); submit_expect(OPT_FAIL_NO_NEW_REV, 0); CHECK(write_count == 0);
    }
    img_opt_enable(); add_frame(0, 1); clear_observation();
    const u32 stuck_old[] = {2}; done_script(stuck_old, 1);
    submit_expect(OPT_FAIL_PL_TIMEOUT, 1);
    CHECK(ctrl_reads >= 3000000 && estimate_reads == 0);
    /* UWB-only 也属于有 anchor；不应伪造超声 USED_REFS。 */
    img_opt_enable(); add_frame(0, 0); img_opt_set_uwb(2, 3.0f, 1);
    clear_observation(); ready_pl(); submit_expect(OPT_OK, 0);
    CHECK(solve_logs[0].win_uwb_valid_cnt == 1 && solve_logs[0].active_us_mask == 0);
}

/* 常量作为独立的回归期望：raw STOP=1，不是再次量化；US scale 保持 100。 */
static void test_init_constants(void)
{
    setup(); clear_observation(); img_opt_init();
    CHECK(write_count == 13 && reg_value(R_STOP) == 1);
    CHECK(reg_value(R_US_SCALE) == 409600u && reg_value(0x2c) == 81920u);
    CHECK(reg_value(0xc) == 82u && reg_value(0x44) == 204800u);
    CHECK(reg_value(R_MI) == (30u | (10u << 5)));
    CHECK(!img_opt_is_enabled() && img_opt_frame_count() == 0);
    img_opt_enable(); add_frame(0, 1); clear_observation(); ready_pl();
    submit_expect(OPT_OK, 1);
    for (size_t i = 0; i < write_count; i++) {
        CHECK(writes[i].address != IMG_OPT_BASE + R_STOP);
        CHECK(writes[i].address != IMG_OPT_BASE + R_US_SCALE);
    }
    CHECK(reg_value(R_STOP) == 1 && reg_value(R_US_SCALE) == 409600u);
}

/* 31st frame 真正覆盖旧环槽，避免“追加未覆盖”掩盖直接读 live window 的错误。 */
static void inject_new_frame(void)
{
    CHECK(!(irq_state & XIL_EXCEPTION_IRQ));
    CHECK(write_count == 1 && writes[0].address == IMG_OPT_BASE + R_VEL);
    add_frame(30, 1);
}
static void check_refs_for_window(unsigned first, unsigned count)
{
    CHECK(ref_count == count);
    for (unsigned n = 0; n < count; n++) {
        unsigned frame = first + n, anchor = frame % 4;
        const exp_used_ref_t *r = &refs[n];
        CHECK(r->frame_idx == frame && r->window_idx == n && r->bs_idx == anchor);
        CHECK(r->meas_id == 100 + frame && r->ref_index == n && r->ref_count == count);
        CHECK(r->meas_boot_id == g_boot_id + frame);
        CHECK(r->imu_ts_us == 1000000u + frame * 20000u);
        CHECK(r->us_ts_us == r->imu_ts_us - 10000 && r->isr_ts_us == r->imu_ts_us - 12000);
        NEAR(r->imu_source_ts_s, 0.5f + (float)frame);
        CHECK(r->dxy_q12 == (int32_t)((frame + 2) * 4096));
        CHECK(r->rel_q12 == (n == 0 ? 82 : 41));
        CHECK(reg_value(R_VEL + n*8) == (frame + 1) * 4096);
        CHECK(reg_value(R_VEL + n*8+4) == (u32)(-(int32_t)((frame + 1) * 4096)));
        CHECK(reg_value(R_VVALID + n*8) == 1 && reg_value(R_VVALID + n*8+4) == 1);
        for (unsigned a = 0; a < 4; a++) {
            CHECK(reg_value(R_UVALID + (n*4+a)*4) == (a == anchor));
            CHECK(reg_value(R_US + (n*4+a)*4) == (a == anchor ? (frame+2)*4096 : 0));
            CHECK(reg_value(R_UTIME + (n*4+a)*4) == (a == anchor ? (n ? 41u : 82u) : 0));
        }
    }
    CHECK(reg_value(R_MI) == (count | (10u << 5)));
}
static void test_snapshot_race(void)
{
    setup(); img_opt_enable();
    for (unsigned n = 0; n < 30; n++) add_frame(n, 1);
    clear_observation(); first_write_hook = inject_new_frame;
    submit_expect(OPT_OK, 30);
    CHECK(first_write_hook == NULL && img_opt_frame_count() == 31);
    CHECK(solve_logs[0].win_rev == 60 && solve_logs[0].win_imu_count == 30);
    check_refs_for_window(0, 30);
    clear_observation(); ready_pl(); submit_expect(OPT_OK, 30);
    CHECK(solve_logs[0].win_rev == 62);
    check_refs_for_window(1, 30); /* s_last_rev 必须只消费之前 snapshot 的 rev */
    clear_observation(); submit_expect(OPT_FAIL_NO_NEW_REV, 0); CHECK(write_count == 0);
}

static void test_done_and_irq(void)
{
    setup(); img_opt_enable(); add_frame(0, 1);
    const u32 old_then_new[] = {2, 2, 2, 0, 0, 2};
    done_script(old_then_new, ARRAY_LEN(old_then_new));
    submit_expect(OPT_OK, 1);
    CHECK(ctrl_reads == ARRAY_LEN(old_then_new) && ctrl_pos == ARRAY_LEN(old_then_new));
    CHECK(status_reads == 1 && estimate_reads == 2);
    /* 包含其他 CPSR 标志，防止只保留 IRQ bit 的 mock 意外放过错误实现。 */
    for (unsigned masked = 0; masked < 2; masked++) {
        irq_state = 0x60000013u | (masked ? XIL_EXCEPTION_IRQ : 0);
        u32 before = irq_state;
        unsigned enables = irq_enable_count;
        u32 outer = exp_irq_save(), inner = exp_irq_save();
        exp_irq_restore(inner); CHECK(irq_state & XIL_EXCEPTION_IRQ);
        exp_irq_restore(outer); CHECK(irq_state == before);
        img_opt_reset_window(); CHECK(irq_state == before);
        img_opt_enable(); CHECK(irq_state == before);
        add_frame(0, 1); CHECK(irq_state == before);
        clear_observation(); ready_pl(); submit_expect(OPT_OK, 1);
        CHECK(irq_state == before);
        if (masked) CHECK(irq_enable_count == enables);
    }
    CHECK(irq_disable_count > 0);
}

/* 覆盖未满/恰好满/一次和多次回卷；每个 MMIO 的输入顺序必须是逻辑时间顺序。 */
static void test_ring_boundaries(void)
{
    setup();
    const unsigned lengths[] = {1, 29, 30, 31, 59, 60, 61};
    for (size_t j = 0; j < ARRAY_LEN(lengths); j++) {
        unsigned length = lengths[j], count = length < 30 ? length : 30;
        img_opt_enable();
        for (unsigned n = 0; n < length; n++) add_frame(n, 1);
        clear_observation(); ready_pl(); submit_expect(OPT_OK, count);
        CHECK(img_opt_frame_count() == length && solve_logs[0].win_imu_count == count);
        CHECK(solve_logs[0].win_rev == length * 2 && solve_logs[0].win_us_valid_cnt == count);
        CHECK(write_count == count * 24 + 2);
        check_refs_for_window(length - count, count);
    }
    img_opt_enable();
    for (unsigned n = 0; n < 30; n++) add_frame(n, 1);
    add_frame(30, 0); /* 复用环槽时必须清 US valid 和 ID，而非保留旧测量 */
    clear_observation(); ready_pl(); submit_expect(OPT_OK, 29);
    for (size_t i = 0; i < ref_count; i++) CHECK(refs[i].meas_id != 100);
    for (unsigned a = 0; a < 4; a++) CHECK(reg_value(R_UVALID + (29*4+a)*4) == 0);
    img_opt_reset_window(); CHECK(img_opt_frame_count() == 0);
    clear_observation(); submit_expect(OPT_FAIL_EMPTY_WIN, 0); CHECK(write_count == 0);
}

/* 日志开关只影响接受记录，完整 AXI 写入（包括 init 和 start）必须逐字相同。 */
static void test_log_toggle(void)
{
    static MmioWrite enabled_writes[WRITE_CAP];
    size_t enabled_count = 0, enabled_calls = 0;
    img_opt_result_t results[2];
    for (unsigned enabled = 0; enabled < 2; enabled++) {
        setup(); clear_observation(); g_exp_log_enable = (uint8_t)enabled;
        img_opt_init(); img_opt_enable();
        for (unsigned n = 0; n < 31; n++) add_frame(n, 1);
        WaveMeasurementIdentity id = { .boot_id=g_boot_id, .measurement_id=999,
            .device_tick_us=777000, .bs_addr=stations[0].addr, .acoustic_slot=0 };
        exp_meas_record_t r;
        us_locator_on_tof(&id, 10.0f, 888000, &r);
        ready_pl(); results[enabled] = img_opt_submit_ex();
        CHECK(results[enabled].reason == OPT_OK);
        if (!enabled) {
            enabled_count = write_count; enabled_calls = log_calls;
            memcpy(enabled_writes, writes, write_count * sizeof(*writes));
            CHECK(meas_count == 0 && solve_count == 0 && ref_count == 0);
            CHECK(log_suppressed == log_calls && log_calls > 0);
        } else {
            CHECK(meas_count == 1 && solve_count == 1 && ref_count == 31);
            CHECK(log_suppressed == 0 && log_calls == enabled_calls);
            CHECK(write_count == enabled_count);
            for (size_t i = 0; i < write_count; i++) {
                CHECK(writes[i].address == enabled_writes[i].address);
                CHECK(writes[i].value == enabled_writes[i].value);
            }
        }
    }
    CHECK(results[0].reason == results[1].reason && results[0].output_valid == results[1].output_valid);
    CHECK(results[0].pl_status_raw == results[1].pl_status_raw);
    NEAR(results[0].x, results[1].x); NEAR(results[0].y, results[1].y);
}

/* 解码真实 wave_stream 输出的少数字段，独立检查身份字节序。 */
static uint32_t le32(const uint8_t *p)
{ return (u32)p[0] | (u32)p[1]<<8 | (u32)p[2]<<16 | (u32)p[3]<<24; }
static uint64_t le64(const uint8_t *p)
{ return le32(p) | (uint64_t)le32(p+4)<<32; }
static void test_bram_identity(void)
{
    setup(); wave_stream_init(lora_config.address, 1000);
    img_opt_enable(); add_frame(0, 0);
    current_slot = 2; peak_tof = 10.0f; now_us = 1234567890123ull;
    IntrHandler(); /* 真实 ISR 分配 ID、绑定时隙、保存 timestamp */
    now_us += 500;
    ConfigParams params = {0};
    CHECK(bram_read_process(&params) == 10.0 && pcm_read_count == DATA_NUM);
    CHECK(meas_count == 1 && meas_logs[0].status_code == EXP_MEAS_OK);
    CHECK(meas_logs[0].boot_id == g_boot_id && meas_logs[0].meas_id == 1);
    CHECK(meas_logs[0].isr_ts_us == now_us-500 && meas_logs[0].proc_ts_us == now_us);
    CHECK(meas_logs[0].slot_id == 2 && meas_logs[0].bs_addr == stations[2].addr);
    CHECK(pri_count == 1 && pri_len == 68 && pri_packet[3] == 1);
    CHECK(le32(pri_packet+12) == g_boot_id && le32(pri_packet+16) == 1);
    CHECK(le64(pri_packet+20) == now_us-500 && pri_packet[32] == 2);
    CHECK(g_us_latest[2].meas_id == 1 && g_us_latest[2].rx_ts_us == now_us-500);
    ready_pl(); submit_expect(OPT_OK, 1);
    CHECK(refs[0].meas_id == 1 && refs[0].isr_ts_us == now_us-500);
    CHECK(refs[0].meas_boot_id == g_boot_id);
    CHECK(refs[0].us_ts_us == now_us && refs[0].bs_idx == 2);
    CHECK(bram_read_process(&params) == 0 && meas_count == 1);
    /* 禁止使用“最新地址”替换 ISR 时已经确定的地址和身份。 */
    now_us += 100; IntrHandler(); stations[2].addr = 0x999;
    now_us += 100; bram_read_process(&params);
    CHECK(meas_logs[1].meas_id == 2 && meas_logs[1].bs_addr == 0x22);
    CHECK(meas_logs[1].status_code == EXP_MEAS_UNKNOWN_BS);
}
static void test_bram_overrun(void)
{
    setup(); wave_stream_init(lora_config.address, 1000); current_slot = 0;
    ConfigParams params = {0};
    now_us = 1000000; IntrHandler(); now_us = 1000100; IntrHandler();
    now_us = 1000200; bram_read_process(&params);
    CHECK(meas_count == 1 && meas_logs[0].status_code == EXP_MEAS_BRAM_OVERRUN);
    CHECK(meas_logs[0].meas_id == 1 && meas_logs[0].isr_ts_us == 1000000);
    CHECK(!meas_logs[0].tof_valid && !meas_logs[0].hdist_valid && pcm_read_count == 0);
    current_slot = 255; now_us += 100; IntrHandler(); bram_read_process(&params);
    CHECK(meas_count == 2 && meas_logs[1].meas_id == 3);
    CHECK(meas_logs[1].status_code == EXP_MEAS_INVALID_SLOT_MAP && slot_counts[0] == 1);
}

/* 真实 wave_stream ID 生成器在优化开关/窗口复位/重同步过程中不可回零。
 * boot-only 初始化调用点由 runner 另做 main.c 源码断言。 */
static void test_wave_lifetime(void)
{
    setup(); wave_stream_init(lora_config.address, 1234);
    WaveMeasurementIdentity a = wave_stream_begin_measurement(0, 2000);
    img_opt_enable(); img_opt_reset_window(); us_locator_sync_anchors();
    WaveMeasurementIdentity b = wave_stream_begin_measurement(1, 3000);
    g_exp_log_enable = 0; img_opt_init(); img_opt_enable();
    WaveMeasurementIdentity c = wave_stream_begin_measurement(2, 4000);
    CHECK(a.measurement_id == 1 && b.measurement_id == 2 && c.measurement_id == 3);
    CHECK(a.boot_id == g_boot_id && b.boot_id == a.boot_id && c.boot_id == a.boot_id);
    CHECK(c.node_addr == lora_config.address && c.device_tick_us == 4000 && c.acoustic_slot == 2);
    CHECK(g_boot_id == 0x31415926u);
    wave_stream_send_range(&c, 1.0f, 2, 4);
    CHECK(pri_count == 1 && le32(pri_packet+16) == 3 && le64(pri_packet+20) == 4000);
}

/* 每个用例用独立进程启动，避免依赖测试间私有静态计数器的复位方式。 */
int main(int argc, char **argv)
{
    const struct { const char *name; void (*run)(void); } tests[] = {
        {"strictslot", test_strictslot}, {"meas_paths", test_meas_paths},
        {"submit_paths", test_submit_paths}, {"init_constants", test_init_constants},
        {"snapshot_race", test_snapshot_race}, {"done_and_irq", test_done_and_irq},
        {"ring_boundaries", test_ring_boundaries}, {"log_toggle", test_log_toggle},
        {"bram_identity", test_bram_identity}, {"bram_overrun", test_bram_overrun},
        {"wave_lifetime", test_wave_lifetime},
    };
    if (argc != 2) { fprintf(stderr, "usage: %s CASE|--list\n", argv[0]); return 2; }
    for (size_t i = 0; i < ARRAY_LEN(tests); i++) {
        if (!strcmp(argv[1], "--list")) puts(tests[i].name);
        else if (!strcmp(argv[1], tests[i].name)) {
            tests[i].run(); printf("PASS %s\n", tests[i].name); return 0;
        }
    }
    return !strcmp(argv[1], "--list") ? 0 : 2;
}
