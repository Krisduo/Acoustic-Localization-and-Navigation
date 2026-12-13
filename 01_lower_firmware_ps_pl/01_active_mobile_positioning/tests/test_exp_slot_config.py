import pathlib
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
HARNESS = r'''
#include "bs_group.h"
#include <assert.h>
#include <stdarg.h>
static unsigned warnings;
void xil_printf(const char *fmt, ...) {
    if (strstr(fmt, "duplicate_slot=")) warnings++;
}
static void apply(const uint8_t slots[4]) {
    uint8_t payload[BS_GROUP_PAYLOAD_LEN] = {0};
    payload[0] = 4;
    for (unsigned i = 0; i < 4; i++) {
        payload[1 + i * BS_ENTRY_SIZE] = i + 1;
        payload[1 + i * BS_ENTRY_SIZE + 14] = slots[i];
    }
    bs_group_parse(payload, sizeof(payload));
    assert(bs_group_has_pending());
    bs_group_apply();
    assert(!bs_group_has_pending());
}
int main(void) {
    const uint8_t valid[4] = {0,1,2,3};
    const uint8_t double_duplicate[4] = {0,0,1,1};
    const uint8_t triple_duplicate[4] = {2,2,2,3};
    const uint8_t illegal_duplicate[4] = {255,255,0,1};
    bs_group_init();
    apply(valid);
    assert(bs_group_duplicate_config_count() == 0);
    apply(double_duplicate);
    assert(bs_group_duplicate_config_count() == 2 && warnings == 2);
    bs_group_apply();
    assert(bs_group_duplicate_config_count() == 2 && warnings == 2);
    apply(triple_duplicate);
    assert(bs_group_duplicate_config_count() == 3 && warnings == 3);
    apply(illegal_duplicate);
    assert(bs_group_duplicate_config_count() == 4 && warnings == 4);
    apply(valid);
    assert(bs_group_duplicate_config_count() == 4 && warnings == 4);
    return 0;
}
'''


class SlotConfigTests(unittest.TestCase):
    def test_production_configuration_counts_without_measurements(self):
        with tempfile.TemporaryDirectory() as directory:
            source = pathlib.Path(directory) / "config_test.c"
            binary = pathlib.Path(directory) / "config_test"
            source.write_text(HARNESS)
            subprocess.run([
                "gcc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2",
                "-fsanitize=undefined", "-fno-sanitize-recover=all",
                "-I", str(ROOT / "tests/ps_stubs"),
                "-I", str(ROOT / "vitis/Node/inc"),
                str(source), str(ROOT / "vitis/Node/src/bs_group.c"),
                "-o", str(binary),
            ], check=True, capture_output=True, text=True)
            subprocess.run([str(binary)], check=True, capture_output=True, text=True)


if __name__ == "__main__":
    unittest.main()
