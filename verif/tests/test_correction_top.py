"""correction_top: streaming behaviour, channel mapping, latency, bit-exactness."""
import numpy as np
from cocotb.triggers import FallingEdge, RisingEdge, Timer

from tb import contract, golden, reference
from tb.env import LENGTH, rng
from tb.harness import verify
from tb.scoreboard import Expected, predict
from tb.stimulus import Trace, random_trace, registers, values, waveform
from tb.stream import check, start

SUITE = "correction_top"


def literal(values_, first_word=1):
    """Hand-written outputs for one burst. +1 row: check() prepends an idle cycle."""
    v = np.asarray(values_, dtype=np.int64).reshape(-1, 4)
    word = np.arange(len(v)) + first_word + 1
    return Expected(word + contract.LOOKAHEAD + contract.EXTRA_PIPELINE, word, v)


# ---- directed, no Python model involved -------------------------------------

@verify(SUITE)
async def directed_identity_and_channel_order(dut):
    """Neutral registers: out = 4 y. Every sample has a unique code."""
    ports = await start(dut)
    y = np.arange(256) * 4 - 510
    await check(dut, ports, Trace.constant_registers(y), expected=literal(4 * y[4:-4]))


@verify(SUITE)
async def directed_registers_reach_their_own_channel(dut):
    """Different offset, gain and skew per lane, one register type at a time."""
    ports = await start(dut)
    y = np.full((8, 4), 100)
    await check(dut, ports, Trace.constant_registers(y, offset=[32, 64, -32, -96]),
                expected=literal(np.tile([404, 408, 396, 388], (6, 1))))
    await check(dut, ports, Trace.constant_registers(y, gain_delta=[1024, -1024, 2047, -2048]),
                expected=literal(np.tile([425, 375, 450, 350], (6, 1))))      # 100 (1 +- 1/16, 1/8) x 4
    # ramp of 32 LSB per sample: slope 32, correction 32 skew / 2^14 output codes
    ramp = np.arange(32) * 32 - 512
    await check(dut, ports, Trace.constant_registers(ramp, skew=[512, -1024, 1536, -2048]),
                expected=literal((4 * ramp.reshape(-1, 4) + [-1, 2, -3, 4])[1:-1]))


@verify(SUITE)
async def directed_constant_input_ignores_skew(dut):
    ports = await start(dut)
    for level in (-512, -1, 0, 1, 511):
        await check(dut, ports, Trace.constant_registers(np.full((6, 4), level), skew=[2047, -2048, 1, -1]),
                    expected=literal(np.full((4, 4), 4 * level)))


@verify(SUITE)
async def directed_fir_impulse_response(dut):
    """Impulse 256 with skew +-1024: the output around it IS the tap set.

    Only one lane has skew, so each tap is also tied to its lane. This catches a
    wrong tap, a wrong sign, a swapped lane and a shifted window.
    """
    ports = await start(dut)
    tail = np.array([1, -3, 6, -15, 0, 15, -6, 3, -1])      # out[p-4 .. p+4] for skew +1024
    for impulse_lane in range(4):
        for skew_lane in range(4):
            for sign in (1, -1):
                y = np.zeros(24, int)
                p = 12 + impulse_lane
                y[p] = 256
                out = np.zeros(24, int)
                on_lane = np.arange(p - 4, p + 5) % 4 == skew_lane
                out[p - 4:p + 5] = np.where(on_lane, sign * tail, 0)
                out[p] += 1024
                skew = np.where(np.arange(4) == skew_lane, 1024 * sign, 0)
                await check(dut, ports, Trace.constant_registers(y, skew=skew), expected=literal(out[4:-4]))


@verify(SUITE)
async def directed_saturation(dut):
    ports = await start(dut)
    for y, g, o, out in [(511, 2047, 511, 2047), (-512, 2047, -512, -2048), (511, 0, 24, 2047), (511, 0, 32, 2047),
                         (511, 0, 16, 2046), (-512, 0, 0, -2048), (-512, 0, -8, -2048), (-512, 0, 8, -2047)]:
        await check(dut, ports, Trace.constant_registers(np.full((4, 4), y), g, o),
                    expected=literal(np.full((2, 4), out)))


@verify(SUITE)
async def directed_valid_and_burst_lengths(dut):
    """A burst of M words yields max(0, M - 2) outputs, for words 1 .. M - 2."""
    ports = await start(dut)
    for m in range(1, 8):
        y = np.arange(4 * m) + 10 * m
        board = await check(dut, ports, Trace.constant_registers(y),
                            expected=literal(4 * y[4:-4] if m > 2 else np.zeros((0, 4))))
        assert board.matched == max(0, m - 2)


@verify(SUITE)
async def directed_latency_in_clock_edges(dut):
    """Counted on the pins: a word appears just after the edge that captures the NEXT word."""
    ports = await start(dut)
    neutral = [0] * 12
    marker = [11, 22, 33, 44]
    ports.drive([1, 0, 0, 0, 0, 0, *neutral])
    await FallingEdge(dut.clk)
    ports.drive([1, 1, 0, 0, 0, 0, *neutral])
    await FallingEdge(dut.clk)
    ports.drive([1, 1, *marker, *neutral])
    edges = 0
    while edges < 10:
        await RisingEdge(dut.clk)
        edges += 1
        await Timer(1, "ns")
        if dut.valid_out.value == 1:
            break
        await FallingEdge(dut.clk)
        ports.drive([1, 1, 0, 0, 0, 0, *neutral])
    # edge 1 captures the marker, edge 2 captures the word after it
    assert edges == 1 + contract.LOOKAHEAD + contract.EXTRA_PIPELINE, f"latency is {edges} edges"
    assert ports.sample() == (True, (44, 88, 132, 176))


@verify(SUITE)
async def directed_reset(dut):
    """Asynchronous, and nothing captured before reset reaches the output after it."""
    ports = await start(dut)
    for _ in range(4 + contract.EXTRA_PIPELINE):
        ports.drive([1, 1, *[500] * 4, *[0] * 12])
        await FallingEdge(dut.clk)
    assert ports.sample() == (True, (2000,) * 4)
    ports.drive([0, 1, *[500] * 4, *[0] * 12])
    await Timer(1, "ns")
    assert dut.valid_out.value == 0, "reset needs a clock edge"
    for _ in range(3):
        await FallingEdge(dut.clk)
        assert dut.valid_out.value == 0
    y = np.arange(20)
    await check(dut, ports, Trace.constant_registers(y), expected=literal(4 * y[4:-4]))


# ---- model comparisons ------------------------------------------------------

@verify(SUITE)
async def golden_configuration_matches_contract(dut):
    """The model configuration describes the same hardware as contract.py."""
    f = golden.FMT
    assert golden.INTS == contract.TAPS
    assert (f.gain_frac, f.offset_frac, f.skew_frac, f.fir_frac, f.data_frac, f.slope_frac, f.out_frac,
            f.rounding, f.saturate_output, f.folded) == (14, 5, 16, 4, 3, 0, 2, "nearest", True, False)
    assert golden.C_LIMITS == tuple(contract.GAIN_ONE + v for v in contract.GAIN_DELTA)
    widths = {"adc_in": 10, "gain_delta": 12, "offset_coeff": 10, "skew_coeff": 12, "corrected_out": 12}
    assert {n: len(getattr(dut, n)[0]) for n in widths} == widths
    # golden model and independent reference agree over random traces
    r = rng("top.two_references")
    for _ in range(5):
        t = random_trace(r, 300)
        a, b = predict(t, "golden"), predict(t, "reference")
        assert np.array_equal(a.values, b.values) and np.array_equal(a.cycle, b.cycle)


@verify(SUITE)
async def circular_boundary_versus_stream(dut):
    """np.roll wraps the record; a stream cannot. Both ways of handling it.

    1. Plain burst: only words 1 .. M - 2 exist in hardware, and they match.
    2. Burst padded with its own last word in front and first word behind: the
       stream then sees exactly the circular windows, so ALL M words match.
    """
    ports = await start(dut)
    r = rng("top.circular")
    y = values(r, contract.ADC, (64, 4))
    regs = registers(r, 4)
    circular = golden.run(y.ravel(), *regs).reshape(-1, 4)

    await check(dut, ports, Trace.constant_registers(y, *regs), expected=literal(circular[1:-1]))
    padded = np.concatenate([y[-1:], y, y[:1]])
    await check(dut, ports, Trace.constant_registers(padded, *regs), expected=literal(circular))
    # the distinction is real: zero-filled neighbours give different edge words
    zeros = np.zeros((1, 4), int)
    open_ended = golden.run(np.concatenate([zeros, zeros, y, zeros, zeros]).ravel(), *regs).reshape(-1, 4)[2:-2]
    assert np.array_equal(open_ended[1:-1], circular[1:-1])
    assert not np.array_equal(open_ended[[0, -1]], circular[[0, -1]])


@verify(SUITE)
async def random_bursts_against_golden(dut):
    """Random bursts, gaps, resets and register sets; every cycle is checked."""
    ports = await start(dut)
    await check(dut, ports, random_trace(rng("top.bursts"), LENGTH))


@verify(SUITE)
async def random_long_streams_against_golden(dut):
    """Fewer, longer bursts with corner registers per channel."""
    ports = await start(dut)
    r = rng("top.long")
    for _ in range(4):
        n = max(LENGTH // 4, 8)
        await check(dut, ports, Trace.constant_registers(waveform(r, 4 * n), *registers(r, 4)))


@verify(SUITE)
async def register_update_while_streaming(dut):
    """Characterises current RTL, which the specification does not define.

    gain_delta and offset act on the word being captured. skew_coeff acts on
    whatever word is being output, which was captured earlier.
    Checked against the independent reference (the model has static registers).
    """
    ports = await start(dut)
    r = rng("top.update")
    n = max(LENGTH // 4, 40)
    t = Trace.constant_registers(waveform(r, 4 * n))
    t.gain_delta, t.offset, t.skew = registers(r, (n, 4))
    hold = r.random(n) < 0.5                       # hold some values for a few words
    for i in np.flatnonzero(hold[1:]) + 1:
        for f in (t.gain_delta, t.offset, t.skew):
            f[i] = f[i - 1]
    await check(dut, ports, t, engine="reference")


@verify(SUITE)
async def skew_change_reaches_a_valid_output(dut):
    """Characterises a hazard; passes either way and logs what the RTL does.

    The last word of a burst is still valid when skew_coeff changes in the next
    cycle. If the output follows, a downstream register captures a wrong value.
    """
    ports = await start(dut)
    ramp = np.arange(12) * 32 - 512
    off, skew = [0] * 8, [512, -1024, 1536, -2048]
    for w in ramp.reshape(3, 4).tolist():
        ports.drive([1, 1, *w, *off, *skew])
        await FallingEdge(dut.clk)
    for _ in range(contract.EXTRA_PIPELINE):
        ports.drive([1, 0, 0, 0, 0, 0, *off, *skew])
        await FallingEdge(dut.clk)
    held = tuple((4 * ramp[4:8] + [-1, 2, -3, 4]).tolist())
    assert ports.sample() == (True, held)
    ports.drive([1, 0, 0, 0, 0, 0, *off, 0, 0, 0, 0])
    await Timer(1, "ns")                        # before the next rising edge
    after = ports.sample()
    assert after in ((True, held), (True, tuple((4 * ramp[4:8]).tolist())))
    if after[1] != held:
        dut._log.warning("OBSERVATION: changing skew_coeff altered corrected_out while valid_out was high")
