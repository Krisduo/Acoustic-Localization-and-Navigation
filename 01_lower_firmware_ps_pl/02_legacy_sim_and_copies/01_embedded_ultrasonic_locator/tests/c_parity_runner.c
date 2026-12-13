/*
 * c_parity_runner.c - 读取共享单帧夹具并输出 C height-aware LS JSON
 *
 * 夹具保存斜距而不是预先舍入的 TOF。C 侧按同一行声速反算 ms TOF，再经过
 * 正式核心的 TOF×声速路径恢复斜距，确保单位换算也包含在一致性检查中。
 */

#include "../inc/sound_speed.h"
#include "../inc/us_ls_core.h"

#include <stdio.h>
#include <stdlib.h>

static int read_non_comment_line(
    FILE *stream,
    char *buffer,
    size_t capacity)
{
    while (fgets(buffer, (int)capacity, stream) != NULL)
    {
        if (buffer[0] != '#' && buffer[0] != '\n')
        {
            return 1;
        }
    }
    return 0;
}

int main(int argc, char **argv)
{
    if (argc != 2)
    {
        fprintf(stderr, "usage: %s FRAME_FIXTURE\n", argv[0]);
        return 2;
    }

    FILE *stream = fopen(argv[1], "r");
    if (stream == NULL)
    {
        perror("open parity fixture");
        return 3;
    }

    char line[512];
    float tag_z_m = 0.0f;
    float initial_x_m = 0.0f;
    float initial_y_m = 0.0f;
    unsigned measurement_count_unsigned = 0;

    if (!read_non_comment_line(stream, line, sizeof(line)) ||
        sscanf(
            line,
            "%f %f %f %u",
            &tag_z_m,
            &initial_x_m,
            &initial_y_m,
            &measurement_count_unsigned) != 4 ||
        measurement_count_unsigned < US_MIN_VALID_NUM ||
        measurement_count_unsigned > US_ANCHOR_NUM)
    {
        fclose(stream);
        fprintf(stderr, "invalid parity fixture header\n");
        return 4;
    }

    uint8_t measurement_count =
        (uint8_t)measurement_count_unsigned;
    UltrasonicSample samples[US_ANCHOR_NUM] = {0};

    sound_speed_init(340.0f);
    us_ls_core_init();
    if (!us_ls_set_tag_z(tag_z_m))
    {
        fclose(stream);
        return 5;
    }

    for (uint8_t i = 0; i < measurement_count; i++)
    {
        unsigned anchor_id_unsigned = 0;
        unsigned address_unsigned = 0;
        float anchor_x_m = 0.0f;
        float anchor_y_m = 0.0f;
        float anchor_z_m = 0.0f;
        float sound_speed_mps = 0.0f;
        float slant_range_m = 0.0f;
        float timestamp_s = 0.0f;

        if (!read_non_comment_line(stream, line, sizeof(line)) ||
            sscanf(
                line,
                "%u %u %f %f %f %f %f %f",
                &anchor_id_unsigned,
                &address_unsigned,
                &anchor_x_m,
                &anchor_y_m,
                &anchor_z_m,
                &sound_speed_mps,
                &slant_range_m,
                &timestamp_s) != 8 ||
            anchor_id_unsigned < 1u ||
            anchor_id_unsigned > US_ANCHOR_NUM ||
            address_unsigned > 65535u)
        {
            fclose(stream);
            fprintf(stderr, "invalid parity fixture row %u\n", (unsigned)i);
            return 6;
        }

        uint8_t anchor_id = (uint8_t)anchor_id_unsigned;
        uint16_t address = (uint16_t)address_unsigned;
        if (!sound_speed_set(address, sound_speed_mps) ||
            !us_ls_set_anchor_full(
                anchor_id - 1u,
                anchor_x_m,
                anchor_y_m,
                anchor_z_m,
                address))
        {
            fclose(stream);
            return 7;
        }

        samples[i].anchor_id = anchor_id;
        samples[i].tof_ms =
            slant_range_m / sound_speed_mps * 1000.0f;
        samples[i].time_s = timestamp_s;
    }
    fclose(stream);

    Position2D position;
    UsLsDiagnostics diagnostics;
    if (!us_process_measurements(
            samples,
            measurement_count,
            &initial_x_m,
            &initial_y_m,
            &position,
            &diagnostics))
    {
        fprintf(
            stderr,
            "C parity solve failed: %s\n",
            us_ls_status_string(diagnostics.status));
        return 8;
    }

    printf(
        "{\"x\":%.9g,\"y\":%.9g,\"time_s\":%.9g,"
        "\"tag_z_m\":%.9g,\"used_num\":%u,"
        "\"residual_rms_m\":%.9g,\"residual_m\":[",
        (double)position.x,
        (double)position.y,
        (double)position.time_s,
        (double)diagnostics.tag_z_m,
        (unsigned)position.used_num,
        (double)diagnostics.residual_rms_m);

    for (uint8_t i = 0; i < diagnostics.used_num; i++)
    {
        printf(
            "%s%.9g",
            (i == 0u) ? "" : ",",
            (double)diagnostics.residual_m[i]);
    }
    printf("],\"measured_slant_m\":[");
    for (uint8_t i = 0; i < diagnostics.used_num; i++)
    {
        printf(
            "%s%.9g",
            (i == 0u) ? "" : ",",
            (double)diagnostics.measured_slant_m[i]);
    }
    printf("],\"sound_speed_mps\":[");
    for (uint8_t i = 0; i < diagnostics.used_num; i++)
    {
        printf(
            "%s%.9g",
            (i == 0u) ? "" : ",",
            (double)diagnostics.sound_speed_mps[i]);
    }
    printf("]}\n");
    return 0;
}
