# RTL coverage report

Seeds [1, 2, 3, 4], length 8000. Only stimulus that passed its check is counted.

## Functional: 317/317 bins

| Point | Bins hit | Missing |
|---|---|---|
| gain_offset.adc | 7/7 | - |
| gain_offset.gain_delta | 7/7 | - |
| gain_offset.offset | 7/7 | - |
| gain_offset.round | 8/8 | - |
| gain_offset.signs | 8/8 | - |
| gain_offset.result | 3/3 | - |
| fir.round | 8/8 | - |
| fir.slope | 7/7 | - |
| fir.tap_signs | 8/8 | - |
| timing.skew | 7/7 | - |
| timing.slope | 7/7 | - |
| timing.round | 8/8 | - |
| timing.saturation | 5/5 | - |
| timing.signs | 8/8 | - |
| buffer.control | 6/6 | - |
| top.adc | 28/28 | - |
| top.gain_delta | 28/28 | - |
| top.offset | 28/28 | - |
| top.skew | 28/28 | - |
| top.saturation | 20/20 | - |
| top.round_yc | 16/16 | - |
| top.round_slope | 16/16 | - |
| top.round_out | 16/16 | - |
| top.slope_x_skew | 16/16 | - |
| top.registers | 4/4 | - |
| top.burst | 6/6 | - |
| top.gap | 3/3 | - |
| top.reset | 4/4 | - |

## Structural (Verilator), points hit at least once

| Bench | Line | Branch | Expression | Toggle |
|---|---|---|---|---|
| gain_offset | 1/1 | - | - | 290/336 |
| sample_buffer | 4/4 | - | 4/4 | 462/462 |
| fir_differentiator | 1/1 | - | - | 636/638 |
| timing_correction | 4/4 | - | - | 282/282 |
| correction_top | 10/10 | - | 4/4 | 2782/2830 |
