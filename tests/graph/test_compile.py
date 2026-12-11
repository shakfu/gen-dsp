"""Tests for C++ code generation from DSP graphs."""

from __future__ import annotations

pydantic = __import__("pytest").importorskip("pydantic")
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from gen_dsp.graph import (
    ADSR,
    SVF,
    Accum,
    Allpass,
    AudioInput,
    AudioOutput,
    BinOp,
    Biquad,
    Buffer,
    BufRead,
    BufSize,
    BufWrite,
    Change,
    Clamp,
    Compare,
    Constant,
    Counter,
    Cycle,
    DCBlock,
    DelayLine,
    DelayRead,
    DelayWrite,
    Delta,
    Elapsed,
    Fold,
    GateOut,
    GateRoute,
    Graph,
    History,
    Latch,
    Lookup,
    Mix,
    MulAccum,
    NamedConstant,
    Noise,
    OnePole,
    Param,
    Pass,
    Peek,
    Phasor,
    PulseOsc,
    RateDiv,
    SampleHold,
    SampleRate,
    SawOsc,
    Scale,
    Select,
    Selector,
    SinOsc,
    Slide,
    SmoothParam,
    Smoothstep,
    Splat,
    TriOsc,
    UnaryOp,
    Wave,
    Wrap,
    compile_graph,
    compile_graph_header,
    compile_graph_to_file,
)

# Hosts such as xtgen compile the output with -Werror; keep it warning-free.
_WARN = ["-Wall", "-Wextra", "-Wshadow", "-Werror"]


def _assert_compiles(graph: Graph) -> None:
    """Compile the graph as C++17 with g++, then as C99 with cc, warning-free.

    The C pass force-includes compile_graph_header(), so -Wmissing-prototypes
    fails if the header misses a function or declares one differently.
    """
    with tempfile.TemporaryDirectory() as tmp:
        header = Path(tmp) / "graph.h"
        header.write_text(compile_graph_header(graph))
        for lang, cmd in (
            ("cpp", ["g++", "-std=c++17", *_WARN, "-x", "c++"]),
            (
                "c",
                [
                    "cc",
                    "-std=c99",
                    "-pedantic-errors",
                    *_WARN,
                    "-Wmissing-prototypes",
                    "-include",
                    str(header),
                    "-x",
                    "c",
                ],
            ),
        ):
            if not shutil.which(cmd[0]):
                pytest.skip(f"{cmd[0]} not available")
            src = Path(tmp) / f"graph.{lang}"
            src.write_text(compile_graph(graph, lang=lang))
            result = subprocess.run(
                [*cmd, "-c", "-o", "/dev/null", str(src)],
                capture_output=True,
                text=True,
                check=False,
            )
            assert result.returncode == 0, f"{cmd[0]} ({lang}) failed:\n{result.stderr}"


class TestStructure:
    """Verify structural elements of generated C++."""

    def test_includes(self, stereo_gain_graph: Graph) -> None:
        code = compile_graph(stereo_gain_graph)
        assert "#include <cmath>" in code
        assert "#include <cstdlib>" in code
        assert "#include <cstdint>" in code

    def test_c_includes_and_typedef(self, fbdelay_graph: Graph) -> None:
        code = compile_graph(fbdelay_graph, lang="c")
        for header in ("math.h", "stdlib.h", "stdint.h", "string.h"):
            assert f"#include <{header}>" in code
        assert "<cmath>" not in code
        assert "typedef struct FbdelayState FbdelayState;" in code
        assert "nullptr" not in code and "return NULL;" in code

    def test_cpp_is_default(self, fbdelay_graph: Graph) -> None:
        assert compile_graph(fbdelay_graph) == compile_graph(fbdelay_graph, lang="cpp")

    def test_unknown_lang_rejected(self, fbdelay_graph: Graph) -> None:
        with pytest.raises(ValueError, match="Unknown lang 'rust'"):
            compile_graph(fbdelay_graph, lang="rust")  # type: ignore[arg-type]

    def test_struct_name_pascal_case(self, stereo_gain_graph: Graph) -> None:
        code = compile_graph(stereo_gain_graph)
        assert "struct StereoGainState {" in code

    def test_function_signatures(self, stereo_gain_graph: Graph) -> None:
        code = compile_graph(stereo_gain_graph)
        assert "StereoGainState* stereo_gain_create(float sr)" in code
        assert "void stereo_gain_destroy(StereoGainState* self)" in code
        assert "stereo_gain_perform(StereoGainState* self, float** ins" in code
        assert "int stereo_gain_num_inputs(void)" in code
        assert "int stereo_gain_num_outputs(void)" in code
        assert "int stereo_gain_num_params(void)" in code

    def test_num_inputs_outputs(self, stereo_gain_graph: Graph) -> None:
        code = compile_graph(stereo_gain_graph)
        assert "return 2; }" in code  # 2 inputs and 2 outputs

    def test_single_name(self) -> None:
        g = Graph(
            name="gain",
            nodes=[Constant(id="c", value=1.0)],
            outputs=[AudioOutput(id="out1", source="c")],
        )
        code = compile_graph(g)
        assert "struct GainState {" in code
        assert "GainState* gain_create(float sr)" in code


class TestNodeEmission:
    """Verify per-node C++ code generation."""

    def test_binop_mul(self, stereo_gain_graph: Graph) -> None:
        code = compile_graph(stereo_gain_graph)
        assert "float scaled1 = in1[i] * gain;" in code

    def test_binop_sub_with_literal(self, onepole_graph: Graph) -> None:
        code = compile_graph(onepole_graph)
        assert "float inv_coeff = 1.0f - coeff;" in code

    def test_binop_add(self, onepole_graph: Graph) -> None:
        code = compile_graph(onepole_graph)
        assert "float result = dry + wet;" in code

    def test_binop_min(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="r")],
            nodes=[BinOp(id="r", op="min", a="in1", b=1.0)],
        )
        code = compile_graph(g)
        assert "float r = fminf(in1[i], 1.0f);" in code

    def test_binop_max(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="r")],
            nodes=[BinOp(id="r", op="max", a="in1", b=0.0)],
        )
        code = compile_graph(g)
        assert "float r = fmaxf(in1[i], 0.0f);" in code

    def test_binop_mod(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="r")],
            nodes=[BinOp(id="r", op="mod", a="in1", b=2.0)],
        )
        code = compile_graph(g)
        assert "float r = fmodf(in1[i], 2.0f);" in code

    def test_binop_pow(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="r")],
            nodes=[BinOp(id="r", op="pow", a="in1", b=2.0)],
        )
        code = compile_graph(g)
        assert "float r = powf(in1[i], 2.0f);" in code

    def test_unaryop_sin(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="s")],
            nodes=[UnaryOp(id="s", op="sin", a="in1")],
        )
        code = compile_graph(g)
        assert "float s = sinf(in1[i]);" in code

    def test_unaryop_neg(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="ng")],
            nodes=[UnaryOp(id="ng", op="neg", a="in1")],
        )
        code = compile_graph(g)
        assert "float ng = -in1[i];" in code

    def test_unaryop_floor(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="r")],
            nodes=[UnaryOp(id="r", op="floor", a="in1")],
        )
        code = compile_graph(g)
        assert "float r = floorf(in1[i]);" in code

    def test_unaryop_ceil(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="r")],
            nodes=[UnaryOp(id="r", op="ceil", a="in1")],
        )
        code = compile_graph(g)
        assert "float r = ceilf(in1[i]);" in code

    def test_unaryop_round(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="r")],
            nodes=[UnaryOp(id="r", op="round", a="in1")],
        )
        code = compile_graph(g)
        assert "float r = roundf(in1[i]);" in code

    def test_unaryop_sign(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="r")],
            nodes=[UnaryOp(id="r", op="sign", a="in1")],
        )
        code = compile_graph(g)
        assert "in1[i] > 0.0f ? 1.0f" in code
        assert "in1[i] < 0.0f ? -1.0f : 0.0f" in code

    def test_clamp(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="c")],
            nodes=[Clamp(id="c", a="in1")],
        )
        code = compile_graph(g)
        assert "fminf(fmaxf(in1[i], 0.0f), 1.0f)" in code

    def test_constant(self) -> None:
        g = Graph(
            name="test",
            outputs=[AudioOutput(id="out1", source="c")],
            nodes=[Constant(id="c", value=3.14)],
        )
        code = compile_graph(g)
        assert "float c = 3.14f;" in code

    def test_phasor(self) -> None:
        g = Graph(
            name="test",
            outputs=[AudioOutput(id="out1", source="p")],
            params=[Param(name="freq", min=0.0, max=20000.0, default=440.0)],
            nodes=[Phasor(id="p", freq="freq")],
        )
        code = compile_graph(g)
        assert "float p = _p_phase;" in code
        assert "_p_phase += freq / sr;" in code
        assert "m_p_phase" in code

    def test_noise(self) -> None:
        g = Graph(
            name="test",
            outputs=[AudioOutput(id="out1", source="nz")],
            nodes=[Noise(id="nz")],
        )
        code = compile_graph(g)
        assert "1664525u" in code
        assert "1013904223u" in code
        assert "m_nz_seed" in code

    def test_compare(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="c")],
            nodes=[Compare(id="c", op="gt", a="in1", b=0.0)],
        )
        code = compile_graph(g)
        assert "float c = (float)(in1[i] > 0.0f);" in code

    def test_compare_all_ops(self) -> None:
        expected = {"gt": ">", "lt": "<", "gte": ">=", "lte": "<=", "eq": "=="}
        for op, sym in expected.items():
            g = Graph(
                name="test",
                inputs=[AudioInput(id="in1")],
                outputs=[AudioOutput(id="out1", source="c")],
                nodes=[Compare(id="c", op=op, a="in1", b=0.0)],
            )
            code = compile_graph(g)
            assert f"(float)(in1[i] {sym} 0.0f)" in code

    def test_select(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="s")],
            nodes=[
                Compare(id="cond", op="gt", a="in1", b=0.0),
                Select(id="s", cond="cond", a="in1", b=0.0),
            ],
        )
        code = compile_graph(g)
        assert "float s = cond != 0.0f ? in1[i] : 0.0f;" in code

    def test_wrap(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="w")],
            nodes=[Wrap(id="w", a="in1")],
        )
        code = compile_graph(g)
        assert "w_range" in code
        assert "fmodf" in code
        assert "w_raw" in code

    def test_fold(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="f")],
            nodes=[Fold(id="f", a="in1")],
        )
        code = compile_graph(g)
        assert "f_range" in code
        assert "f_t" in code
        assert "fmodf" in code

    def test_mix(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="m")],
            nodes=[
                Constant(id="one", value=1.0),
                Mix(id="m", a="in1", b="one", t=0.5),
            ],
        )
        code = compile_graph(g)
        assert "float m = in1[i] + (one - in1[i]) * 0.5f;" in code


class TestDeltaChangeState:
    """Verify Delta and Change state management."""

    def test_delta_struct_field(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="d")],
            nodes=[Delta(id="d", a="in1")],
        )
        code = compile_graph(g)
        assert "float m_d_prev;" in code

    def test_delta_init(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="d")],
            nodes=[Delta(id="d", a="in1")],
        )
        code = compile_graph(g)
        assert "self->m_d_prev = 0.0f;" in code

    def test_delta_load_save(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="d")],
            nodes=[Delta(id="d", a="in1")],
        )
        code = compile_graph(g)
        assert "float _d_prev = self->m_d_prev;" in code
        assert "self->m_d_prev = _d_prev;" in code

    def test_delta_compute(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="d")],
            nodes=[Delta(id="d", a="in1")],
        )
        code = compile_graph(g)
        assert "float _d_cur = in1[i];" in code
        assert "float d = _d_cur - _d_prev;" in code
        assert "_d_prev = _d_cur;" in code

    def test_change_struct_field(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="c")],
            nodes=[Change(id="c", a="in1")],
        )
        code = compile_graph(g)
        assert "float m_c_prev;" in code

    def test_change_compute(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="c")],
            nodes=[Change(id="c", a="in1")],
        )
        code = compile_graph(g)
        assert "float _c_cur = in1[i];" in code
        assert "(_c_cur != _c_prev) ? 1.0f : 0.0f" in code
        assert "_c_prev = _c_cur;" in code


class TestInverseTrig:
    """Verify inverse trig code generation."""

    def test_atan(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="r")],
            nodes=[UnaryOp(id="r", op="atan", a="in1")],
        )
        code = compile_graph(g)
        assert "float r = atanf(in1[i]);" in code

    def test_asin(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="r")],
            nodes=[UnaryOp(id="r", op="asin", a="in1")],
        )
        code = compile_graph(g)
        assert "float r = asinf(in1[i]);" in code

    def test_acos(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="r")],
            nodes=[UnaryOp(id="r", op="acos", a="in1")],
        )
        code = compile_graph(g)
        assert "float r = acosf(in1[i]);" in code


class TestFilterNodes:
    """Verify filter node code generation."""

    def test_biquad_struct_fields(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="bq")],
            nodes=[Biquad(id="bq", a="in1", b0=1.0, b1=0.0, b2=0.0, a1=0.0, a2=0.0)],
        )
        code = compile_graph(g)
        assert "float m_bq_s1;" in code
        assert "float m_bq_s2;" in code

    def test_biquad_compute(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="bq")],
            nodes=[Biquad(id="bq", a="in1", b0=1.0, b1=0.0, b2=0.0, a1=0.0, a2=0.0)],
        )
        code = compile_graph(g)
        assert "float _bq_in = in1[i];" in code
        assert "float bq = 1.0f * _bq_in + _bq_s1;" in code
        assert "_bq_s1 =" in code
        assert "_bq_s2 =" in code

    def test_svf_lp(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="f")],
            params=[Param(name="freq", default=1000.0), Param(name="q", default=0.707)],
            nodes=[SVF(id="f", a="in1", freq="freq", q="q", mode="lp")],
        )
        code = compile_graph(g)
        assert "tanf(" in code
        assert "float f = _f_v2;" in code

    def test_svf_hp(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="f")],
            nodes=[SVF(id="f", a="in1", freq=1000.0, q=0.707, mode="hp")],
        )
        code = compile_graph(g)
        assert "float f = in1[i] - _f_k * _f_v1 - _f_v2;" in code

    def test_svf_bp(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="f")],
            nodes=[SVF(id="f", a="in1", freq=1000.0, q=0.707, mode="bp")],
        )
        code = compile_graph(g)
        assert "float f = _f_v1;" in code

    def test_svf_notch(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="f")],
            nodes=[SVF(id="f", a="in1", freq=1000.0, q=0.707, mode="notch")],
        )
        code = compile_graph(g)
        assert "float f = in1[i] - _f_k * _f_v1;" in code

    def test_onepole_compute(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="op")],
            nodes=[OnePole(id="op", a="in1", coeff=0.5)],
        )
        code = compile_graph(g)
        assert "float m_op_prev;" in code
        assert "0.5f * in1[i] + (1.0f - 0.5f) * _op_prev" in code
        assert "_op_prev = op;" in code

    def test_dcblock_compute(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="dc")],
            nodes=[DCBlock(id="dc", a="in1")],
        )
        code = compile_graph(g)
        assert "float m_dc_xprev;" in code
        assert "float m_dc_yprev;" in code
        assert "0.995f" in code
        assert "_dc_xprev = _dc_x;" in code
        assert "_dc_yprev = dc;" in code

    def test_allpass_compute(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="ap")],
            nodes=[Allpass(id="ap", a="in1", coeff=0.5)],
        )
        code = compile_graph(g)
        assert "float m_ap_xprev;" in code
        assert "float m_ap_yprev;" in code
        assert "_ap_xprev = _ap_x;" in code
        assert "_ap_yprev = ap;" in code


class TestOscillatorNodes:
    """Verify oscillator node code generation."""

    def test_sinosc_compute(self) -> None:
        g = Graph(
            name="test",
            outputs=[AudioOutput(id="out1", source="s")],
            nodes=[SinOsc(id="s", freq=440.0)],
        )
        code = compile_graph(g)
        assert "sinf(6.28318530f * _s_phase)" in code
        assert "_s_phase +=" in code
        assert "m_s_phase" in code

    def test_triosc_compute(self) -> None:
        g = Graph(
            name="test",
            outputs=[AudioOutput(id="out1", source="t")],
            nodes=[TriOsc(id="t", freq=440.0)],
        )
        code = compile_graph(g)
        assert "4.0f * fabsf(_t_phase - 0.5f) - 1.0f" in code
        assert "_t_phase +=" in code

    def test_sawosc_compute(self) -> None:
        g = Graph(
            name="test",
            outputs=[AudioOutput(id="out1", source="s")],
            nodes=[SawOsc(id="s", freq=440.0)],
        )
        code = compile_graph(g)
        assert "2.0f * _s_phase - 1.0f" in code
        assert "_s_phase +=" in code

    def test_pulseosc_compute(self) -> None:
        g = Graph(
            name="test",
            outputs=[AudioOutput(id="out1", source="p")],
            nodes=[PulseOsc(id="p", freq=440.0, width=0.5)],
        )
        code = compile_graph(g)
        assert "p_phase < 0.5f ? 1.0f : -1.0f" in code
        assert "p_phase +=" in code

    def test_oscillator_phase_state(self) -> None:
        g = Graph(
            name="test",
            outputs=[AudioOutput(id="out1", source="s")],
            nodes=[SinOsc(id="s", freq=440.0)],
        )
        code = compile_graph(g)
        assert "float m_s_phase;" in code
        assert "float _s_phase = self->m_s_phase;" in code
        assert "self->m_s_phase = _s_phase;" in code


class TestStateTimingNodes:
    """Verify state/timing node code generation."""

    def test_sample_hold_struct(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="sh")],
            nodes=[SampleHold(id="sh", a="in1", trig=0.0)],
        )
        code = compile_graph(g)
        assert "float m_sh_held;" in code
        assert "float m_sh_ptrig;" in code

    def test_sample_hold_compute(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="sh")],
            nodes=[SampleHold(id="sh", a="in1", trig=0.0)],
        )
        code = compile_graph(g)
        assert "_sh_held = in1[i];" in code
        assert "float sh = _sh_held;" in code

    def test_latch_compute(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="la")],
            nodes=[Latch(id="la", a="in1", trig=0.0)],
        )
        code = compile_graph(g)
        assert "_la_ptrig <= 0.0f && _la_t > 0.0f" in code
        assert "_la_held = in1[i];" in code
        assert "float la = _la_held;" in code

    def test_accum_compute(self) -> None:
        g = Graph(
            name="test",
            outputs=[AudioOutput(id="out1", source="ac")],
            nodes=[Accum(id="ac", incr=1.0, reset=0.0)],
        )
        code = compile_graph(g)
        assert "float m_ac_sum;" in code
        assert "_ac_sum += 1.0f;" in code
        assert "float ac = _ac_sum;" in code

    def test_counter_int_state(self) -> None:
        g = Graph(
            name="test",
            outputs=[AudioOutput(id="out1", source="ct")],
            nodes=[Counter(id="ct", trig=0.0, max=16.0)],
        )
        code = compile_graph(g)
        assert "int m_ct_count;" in code
        assert "_ct_count++;" in code
        assert "(int)16.0f" in code
        assert "float ct = (float)_ct_count;" in code

    def test_counter_ptrig(self) -> None:
        g = Graph(
            name="test",
            outputs=[AudioOutput(id="out1", source="ct")],
            nodes=[Counter(id="ct", trig=0.0, max=16.0)],
        )
        code = compile_graph(g)
        assert "float m_ct_ptrig;" in code
        assert "_ct_ptrig <= 0.0f && _ct_t > 0.0f" in code


class TestInterpolatedDelayRead:
    """Verify interpolated delay read code generation."""

    def _make_delay_graph(self, interp: str) -> Graph:
        return Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="rd")],
            params=[Param(name="tap_pos", min=0.0, max=48000.0, default=100.0)],
            nodes=[
                DelayLine(id="dl", max_samples=48000),
                DelayRead(id="rd", delay="dl", tap="tap_pos", interp=interp),
                DelayWrite(id="dw", delay="dl", value="in1"),
            ],
        )

    def test_none_interp(self) -> None:
        code = compile_graph(self._make_delay_graph("none"))
        assert "_rd_pos" in code
        assert "_dl_buf[_rd_pos]" in code
        # Should NOT have fractional tap
        assert "rd_ftap" not in code

    def test_linear_interp(self) -> None:
        code = compile_graph(self._make_delay_graph("linear"))
        assert "_rd_ftap" in code
        assert "_rd_itap" in code
        assert "_rd_frac" in code
        assert "_rd_i0" in code
        assert "_rd_i1" in code
        # Linear interpolation formula
        assert "_dl_buf[_rd_i0]" in code
        assert "_dl_buf[_rd_i1]" in code

    def test_cubic_interp(self) -> None:
        code = compile_graph(self._make_delay_graph("cubic"))
        assert "rd_ftap" in code
        assert "rd_ym1" in code
        assert "rd_y0" in code
        assert "rd_y1" in code
        assert "rd_y2" in code
        assert "rd_c0" in code
        assert "rd_c1" in code
        assert "rd_c2" in code
        assert "rd_c3" in code


class TestHistoryState:
    """Verify History node state management."""

    def test_history_struct_field(self, onepole_graph: Graph) -> None:
        code = compile_graph(onepole_graph)
        assert "float h_prev;" in code

    def test_history_preloop_load(self, onepole_graph: Graph) -> None:
        code = compile_graph(onepole_graph)
        assert "float prev = self->h_prev;" in code

    def test_history_postloop_save(self, onepole_graph: Graph) -> None:
        code = compile_graph(onepole_graph)
        assert "self->h_prev = prev;" in code

    def test_history_writeback_in_loop(self, onepole_graph: Graph) -> None:
        code = compile_graph(onepole_graph)
        # History write-back: prev = result; (inside loop, after node computations)
        assert "        prev = result;" in code


class TestDelayLine:
    """Verify delay line code generation."""

    def test_delay_struct_fields(self, fbdelay_graph: Graph) -> None:
        code = compile_graph(fbdelay_graph)
        assert "float* m_dline_buf;" in code
        assert "int m_dline_len;" in code
        assert "int m_dline_wr;" in code

    def test_delay_calloc(self, fbdelay_graph: Graph) -> None:
        code = compile_graph(fbdelay_graph)
        assert "calloc(48000, sizeof(float))" in code

    def test_delay_free(self, fbdelay_graph: Graph) -> None:
        code = compile_graph(fbdelay_graph)
        assert "free(self->m_dline_buf);" in code

    def test_delay_write_pointer(self, fbdelay_graph: Graph) -> None:
        code = compile_graph(fbdelay_graph)
        assert "_dline_buf[_dline_wr]" in code
        assert "_dline_wr = (_dline_wr + 1) % _dline_len;" in code

    def test_delay_read(self, fbdelay_graph: Graph) -> None:
        code = compile_graph(fbdelay_graph)
        assert "_dline_wr - (int)(tap)" in code
        assert "_dline_buf[_delayed_pos]" in code


class TestParamAPI:
    """Verify parameter introspection functions."""

    def test_param_name(self, onepole_graph: Graph) -> None:
        code = compile_graph(onepole_graph)
        assert 'return "coeff";' in code

    def test_param_min_max(self, onepole_graph: Graph) -> None:
        code = compile_graph(onepole_graph)
        assert "return 0.0f;" in code  # min
        assert "return 0.999f;" in code  # max

    def test_set_param(self, onepole_graph: Graph) -> None:
        code = compile_graph(onepole_graph)
        assert "self->p_coeff = value;" in code

    def test_get_param(self, onepole_graph: Graph) -> None:
        code = compile_graph(onepole_graph)
        assert "return self->p_coeff;" in code

    def test_multiple_params(self, fbdelay_graph: Graph) -> None:
        code = compile_graph(fbdelay_graph)
        assert 'return "delay_ms";' in code
        assert 'return "feedback";' in code
        assert 'return "mix";' in code


class TestEdgeCases:
    """Error conditions and edge cases."""

    def test_empty_graph_compiles(self) -> None:
        g = Graph(name="empty")
        code = compile_graph(g)
        assert "struct EmptyState {" in code
        assert "return 0; }" in code

    def test_invalid_graph_raises(self) -> None:
        g = Graph(
            name="bad",
            nodes=[BinOp(id="a", op="add", a="missing", b=0.0)],
            outputs=[AudioOutput(id="out1", source="a")],
        )
        with pytest.raises(ValueError, match="Invalid graph"):
            compile_graph(g)

    def test_invalid_c_identifier_raises(self) -> None:
        g = Graph(
            name="test",
            nodes=[Constant(id="my-node", value=1.0)],
            outputs=[AudioOutput(id="out1", source="my-node")],
        )
        with pytest.raises(ValueError, match="not a valid C identifier"):
            compile_graph(g)

    def test_invalid_param_name_raises(self) -> None:
        g = Graph(
            name="test",
            params=[Param(name="my param")],
            nodes=[Constant(id="c", value=1.0)],
            outputs=[AudioOutput(id="out1", source="c")],
        )
        with pytest.raises(ValueError, match="not a valid C identifier"):
            compile_graph(g)


class TestCompileToFile:
    """Verify compile_graph_to_file writes to disk."""

    def test_writes_file(self, stereo_gain_graph: Graph, tmp_path: Path) -> None:
        out = compile_graph_to_file(stereo_gain_graph, tmp_path / "build")
        assert out.exists()
        assert out.name == "stereo_gain.cpp"
        assert "StereoGainState" in out.read_text()

    def test_writes_c_file(self, stereo_gain_graph: Graph, tmp_path: Path) -> None:
        out = compile_graph_to_file(stereo_gain_graph, tmp_path, lang="c")
        assert out.name == "stereo_gain.c"
        assert "#include <math.h>" in out.read_text()

    def test_writes_c_header(self, stereo_gain_graph: Graph, tmp_path: Path) -> None:
        compile_graph_to_file(stereo_gain_graph, tmp_path, lang="c")
        header = (tmp_path / "stereo_gain.h").read_text()
        assert "typedef struct StereoGainState StereoGainState;" in header
        assert "void stereo_gain_perform(StereoGainState* self," in header
        assert not (tmp_path / "stereo_gain.hpp").exists()

    def test_cpp_writes_no_header(
        self, stereo_gain_graph: Graph, tmp_path: Path
    ) -> None:
        compile_graph_to_file(stereo_gain_graph, tmp_path)
        assert not (tmp_path / "stereo_gain.h").exists()

    @pytest.mark.skipif(
        not (shutil.which("cc") and shutil.which("c++")), reason="cc and c++ required"
    )
    def test_cpp_host_links_c_object(
        self, fbdelay_graph: Graph, tmp_path: Path
    ) -> None:
        """A C++ host links the C object through the header's extern "C"."""
        compile_graph_to_file(fbdelay_graph, tmp_path, lang="c")
        (tmp_path / "host.cpp").write_text(
            '#include "fbdelay.h"\n'
            "int main() {\n"
            "    FbdelayState* s = fbdelay_create(48000.0f);\n"
            "    float in[4] = {1, 0, 0, 0}, out[4];\n"
            "    float* ins[1] = {in};\n"
            "    float* outs[1] = {out};\n"
            "    fbdelay_perform(s, ins, outs, 4);\n"
            "    fbdelay_destroy(s);\n"
            "    return fbdelay_num_inputs() == 1 ? 0 : 1;\n"
            "}\n"
        )
        steps = [
            ["cc", "-std=c99", "-c", "fbdelay.c", "-o", "fbdelay.o"],
            ["c++", "-std=c++17", "host.cpp", "fbdelay.o", "-o", "host"],
            ["./host"],
        ]
        for cmd in steps:
            result = subprocess.run(
                cmd, cwd=tmp_path, capture_output=True, text=True, check=False
            )
            assert result.returncode == 0, f"{cmd}:\n{result.stderr}"

    def test_creates_directory(self, onepole_graph: Graph, tmp_path: Path) -> None:
        build_dir = tmp_path / "nested" / "build"
        assert not build_dir.exists()
        out = compile_graph_to_file(onepole_graph, build_dir)
        assert build_dir.is_dir()
        assert out == build_dir / "onepole.cpp"

    def test_returns_path(self, fbdelay_graph: Graph, tmp_path: Path) -> None:
        out = compile_graph_to_file(fbdelay_graph, tmp_path)
        assert isinstance(out, Path)
        assert out.parent == tmp_path


class TestBufferNodes:
    """Verify buffer node code generation."""

    def _make_buf_graph(self, *extra_nodes, output_src="br") -> Graph:
        nodes = [Buffer(id="buf", size=1024)]
        nodes.extend(extra_nodes)
        return Graph(
            name="test",
            outputs=[AudioOutput(id="out1", source=output_src)],
            nodes=nodes,
        )

    def test_buffer_struct_fields(self) -> None:
        g = self._make_buf_graph(
            BufRead(id="br", buffer="buf", index=0.0),
        )
        code = compile_graph(g)
        assert "float* m_buf_buf;" in code
        assert "int m_buf_len;" in code

    def test_buffer_calloc(self) -> None:
        g = self._make_buf_graph(
            BufRead(id="br", buffer="buf", index=0.0),
        )
        code = compile_graph(g)
        assert "calloc(1024, sizeof(float))" in code

    def test_buffer_fill_sine(self) -> None:
        g = Graph(
            name="test",
            outputs=[AudioOutput(id="out1", source="br")],
            nodes=[
                Buffer(id="buf", size=512, fill="sine"),
                BufRead(id="br", buffer="buf", index=0.0),
            ],
        )
        code = compile_graph(g)
        assert "sinf(2.0f * 3.14159265f" in code
        assert "/ (float)512)" in code

    def test_buffer_fill_sine_reset(self) -> None:
        g = Graph(
            name="test",
            outputs=[AudioOutput(id="out1", source="br")],
            nodes=[
                Buffer(id="buf", size=256, fill="sine"),
                BufRead(id="br", buffer="buf", index=0.0),
            ],
        )
        code = compile_graph(g)
        # reset() should refill with sine, not memset to 0
        assert (
            "memset" not in code
            or "m_buf_buf" not in code.split("reset")[1].split("sinf")[0]
        )
        # The reset function should contain sinf
        reset_section = code.split("_reset(")[1]
        assert "sinf(" in reset_section

    def test_buffer_free(self) -> None:
        g = self._make_buf_graph(
            BufRead(id="br", buffer="buf", index=0.0),
        )
        code = compile_graph(g)
        assert "free(self->m_buf_buf);" in code

    def test_bufread_none_interp(self) -> None:
        g = self._make_buf_graph(
            BufRead(id="br", buffer="buf", index=0.0),
        )
        code = compile_graph(g)
        assert "int _br_idx = (int)(0.0f);" in code
        assert "if (_br_idx < 0) _br_idx = 0;" in code
        assert "if (_br_idx >= _buf_len) _br_idx = _buf_len - 1;" in code
        assert "float br = _buf_buf[_br_idx];" in code

    def test_bufread_linear_interp(self) -> None:
        g = self._make_buf_graph(
            BufRead(id="br", buffer="buf", index=0.0, interp="linear"),
        )
        code = compile_graph(g)
        assert "_br_fidx" in code
        assert "_br_frac" in code
        assert "_br_i0" in code
        assert "_br_i1" in code
        assert "_br_s0" in code
        assert "_br_s1" in code
        # Clamped indices
        assert "if (_br_i0 < 0) _br_i0 = 0;" in code
        assert "if (_br_i1 >= _buf_len) _br_i1 = _buf_len - 1;" in code

    def test_bufread_cubic_interp(self) -> None:
        g = self._make_buf_graph(
            BufRead(id="br", buffer="buf", index=0.0, interp="cubic"),
        )
        code = compile_graph(g)
        assert "br_fidx" in code
        assert "br_ym1" in code
        assert "br_y0" in code
        assert "br_y1" in code
        assert "br_y2" in code
        assert "br_c0" in code
        assert "br_c1" in code
        assert "br_c2" in code
        assert "br_c3" in code
        assert "br_im1" in code
        assert "br_i2" in code

    def test_bufwrite_compute(self) -> None:
        g = self._make_buf_graph(
            BufRead(id="br", buffer="buf", index=0.0),
            BufWrite(id="bw", buffer="buf", index=0.0, value=1.0),
        )
        code = compile_graph(g)
        assert "int _bw_idx = (int)(0.0f);" in code
        assert "if (_bw_idx >= 0 && _bw_idx < _buf_len)" in code
        assert "_buf_buf[_bw_idx] = 1.0f;" in code
        # BufWrite is side-effect only -- no output variable
        assert "float bw " not in code
        assert "float bw=" not in code

    def test_bufsize_compute(self) -> None:
        g = self._make_buf_graph(
            BufSize(id="bs", buffer="buf"),
            output_src="bs",
        )
        code = compile_graph(g)
        assert "float bs = (float)self->m_buf_len;" in code


class TestBufferAPI:
    """Verify buffer introspection API functions."""

    def test_num_buffers(self) -> None:
        g = Graph(
            name="test",
            outputs=[AudioOutput(id="out1", source="br")],
            nodes=[
                Buffer(id="buf1", size=1024),
                Buffer(id="buf2", size=2048),
                BufRead(id="br", buffer="buf1", index=0.0),
            ],
        )
        code = compile_graph(g)
        assert "int test_num_buffers(void) { return 2; }" in code

    def test_buffer_name(self) -> None:
        g = Graph(
            name="test",
            outputs=[AudioOutput(id="out1", source="br")],
            nodes=[
                Buffer(id="wt", size=1024),
                BufRead(id="br", buffer="wt", index=0.0),
            ],
        )
        code = compile_graph(g)
        assert 'return "wt";' in code

    def test_buffer_size(self) -> None:
        g = Graph(
            name="test",
            outputs=[AudioOutput(id="out1", source="br")],
            nodes=[
                Buffer(id="wt", size=1024),
                BufRead(id="br", buffer="wt", index=0.0),
            ],
        )
        code = compile_graph(g)
        assert "return self->m_wt_len;" in code

    def test_get_buffer(self) -> None:
        g = Graph(
            name="test",
            outputs=[AudioOutput(id="out1", source="br")],
            nodes=[
                Buffer(id="wt", size=1024),
                BufRead(id="br", buffer="wt", index=0.0),
            ],
        )
        code = compile_graph(g)
        assert "return self->m_wt_buf;" in code

    def test_set_buffer(self) -> None:
        g = Graph(
            name="test",
            outputs=[AudioOutput(id="out1", source="br")],
            nodes=[
                Buffer(id="wt", size=1024),
                BufRead(id="br", buffer="wt", index=0.0),
            ],
        )
        code = compile_graph(g)
        assert "dst = self->m_wt_buf; cap = self->m_wt_len;" in code
        assert "int copy_len = len < cap ? len : cap;" in code
        assert "for (int i = 0; i < copy_len; i++) dst[i] = data[i];" in code
        assert "for (int i = copy_len; i < cap; i++) dst[i] = 0.0f;" in code

    def test_no_buffers_api(self) -> None:
        g = Graph(
            name="test",
            outputs=[AudioOutput(id="out1", source="c")],
            nodes=[Constant(id="c", value=1.0)],
        )
        code = compile_graph(g)
        assert "int test_num_buffers(void) { return 0; }" in code


class TestRateDiv:
    """Verify RateDiv node code generation."""

    def test_struct_fields(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="rd")],
            nodes=[RateDiv(id="rd", a="in1", divisor=4.0)],
        )
        code = compile_graph(g)
        assert "int m_rd_count;" in code
        assert "float m_rd_held;" in code

    def test_init(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="rd")],
            nodes=[RateDiv(id="rd", a="in1", divisor=4.0)],
        )
        code = compile_graph(g)
        assert "self->m_rd_count = 0;" in code
        assert "self->m_rd_held = 0.0f;" in code

    def test_load_save(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="rd")],
            nodes=[RateDiv(id="rd", a="in1", divisor=4.0)],
        )
        code = compile_graph(g)
        assert "int _rd_count = self->m_rd_count;" in code
        assert "float _rd_held = self->m_rd_held;" in code
        assert "self->m_rd_count = _rd_count;" in code
        assert "self->m_rd_held = _rd_held;" in code

    def test_compute(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="rd")],
            nodes=[RateDiv(id="rd", a="in1", divisor=4.0)],
        )
        code = compile_graph(g)
        assert "if (_rd_count == 0) _rd_held = in1[i];" in code
        assert "_rd_count++;" in code
        assert "if (_rd_count >= (int)4.0f) _rd_count = 0;" in code
        assert "float rd = _rd_held;" in code


class TestScale:
    """Verify Scale node code generation."""

    def test_compute(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="sc")],
            nodes=[
                Scale(id="sc", a="in1", in_lo=-1.0, in_hi=1.0, out_lo=0.0, out_hi=10.0)
            ],
        )
        code = compile_graph(g)
        assert "_sc_inrange" in code
        assert "_sc_outrange" in code
        assert "float sc =" in code

    def test_hoisted_when_param_only(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="r")],
            params=[Param(name="val", default=0.5)],
            nodes=[
                Scale(id="sc", a="val", in_lo=0.0, in_hi=1.0, out_lo=0.0, out_hi=10.0),
                BinOp(id="r", op="mul", a="in1", b="sc"),
            ],
        )
        code = compile_graph(g)
        loop_pos = code.index("for (int i")
        sc_pos = code.index("float sc =")
        assert sc_pos < loop_pos, "param-only Scale should be hoisted"


class TestSmoothParam:
    """Verify SmoothParam node code generation."""

    def test_struct_field(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="sp")],
            nodes=[SmoothParam(id="sp", a="in1", coeff=0.99)],
        )
        code = compile_graph(g)
        assert "float m_sp_prev;" in code

    def test_compute(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="sp")],
            nodes=[SmoothParam(id="sp", a="in1", coeff=0.99)],
        )
        code = compile_graph(g)
        assert "(1.0f - 0.99f) * in1[i] + 0.99f * _sp_prev" in code
        assert "_sp_prev = sp;" in code

    def test_never_hoisted(self) -> None:
        g = Graph(
            name="test",
            outputs=[AudioOutput(id="out1", source="sp")],
            params=[Param(name="val", default=0.5)],
            nodes=[SmoothParam(id="sp", a="val", coeff=0.99)],
        )
        code = compile_graph(g)
        loop_pos = code.index("for (int i")
        sp_pos = code.index("float sp =")
        assert sp_pos > loop_pos, "stateful SmoothParam should stay in loop"


class TestPeek:
    """Verify Peek node code generation."""

    def test_struct_field(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="pk")],
            nodes=[Peek(id="pk", a="in1")],
        )
        code = compile_graph(g)
        assert "float m_pk_value;" in code

    def test_passthrough(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="pk")],
            nodes=[Peek(id="pk", a="in1")],
        )
        code = compile_graph(g)
        assert "float pk = in1[i];" in code
        assert "pk_value = pk;" in code

    def test_api_num_peeks(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="pk")],
            nodes=[Peek(id="pk", a="in1")],
        )
        code = compile_graph(g)
        assert "int test_num_peeks(void) { return 1; }" in code

    def test_api_peek_name(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="pk")],
            nodes=[Peek(id="pk", a="in1")],
        )
        code = compile_graph(g)
        assert 'return "pk";' in code

    def test_api_get_peek(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="pk")],
            nodes=[Peek(id="pk", a="in1")],
        )
        code = compile_graph(g)
        assert "return self->m_pk_value;" in code

    def test_no_peeks_api(self) -> None:
        g = Graph(
            name="test",
            outputs=[AudioOutput(id="out1", source="c")],
            nodes=[Constant(id="c", value=1.0)],
        )
        code = compile_graph(g)
        assert "int test_num_peeks(void) { return 0; }" in code


@pytest.mark.skipif(not shutil.which("g++"), reason="g++ not available")
class TestGccCompilation:
    """Integration: verify generated C++ compiles with g++."""

    def _compile_check(self, graph: Graph) -> None:
        _assert_compiles(graph)

    def test_stereo_gain_compiles(self, stereo_gain_graph: Graph) -> None:
        self._compile_check(stereo_gain_graph)

    def test_onepole_compiles(self, onepole_graph: Graph) -> None:
        self._compile_check(onepole_graph)

    def test_fbdelay_compiles(self, fbdelay_graph: Graph) -> None:
        self._compile_check(fbdelay_graph)

    def test_all_node_types_compile(self) -> None:
        """Graph exercising every node type compiles."""
        g = Graph(
            name="all_nodes",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="clamped")],
            params=[Param(name="freq", min=0.0, max=20000.0, default=440.0)],
            nodes=[
                Constant(id="half", value=0.5),
                BinOp(id="scaled", op="mul", a="in1", b="half"),
                BinOp(id="mn", op="min", a="in1", b="half"),
                BinOp(id="mx", op="max", a="in1", b="half"),
                BinOp(id="md", op="mod", a="in1", b="half"),
                BinOp(id="pw", op="pow", a="in1", b="half"),
                UnaryOp(id="shaped", op="tanh", a="scaled"),
                UnaryOp(id="fl", op="floor", a="in1"),
                UnaryOp(id="cl", op="ceil", a="in1"),
                UnaryOp(id="rn", op="round", a="in1"),
                UnaryOp(id="sg", op="sign", a="in1"),
                UnaryOp(id="at", op="atan", a="in1"),
                UnaryOp(id="asi", op="asin", a="in1"),
                UnaryOp(id="aco", op="acos", a="in1"),
                History(id="prev", input="clamped"),
                BinOp(id="mixed", op="add", a="shaped", b="prev"),
                Clamp(id="clamped", a="mixed"),
                Phasor(id="lfo", freq="freq"),
                Noise(id="noise"),
                DelayLine(id="dl", max_samples=4800),
                DelayRead(id="tap_out", delay="dl", tap="half"),
                DelayRead(id="tap_lin", delay="dl", tap="half", interp="linear"),
                DelayRead(id="tap_cub", delay="dl", tap="half", interp="cubic"),
                DelayWrite(id="dl_wr", delay="dl", value="scaled"),
                Compare(id="cmp", op="gt", a="in1", b=0.0),
                Select(id="sel", cond="cmp", a="in1", b=0.0),
                Wrap(id="wr", a="in1"),
                Fold(id="fo", a="in1"),
                Mix(id="mxn", a="in1", b="half", t=0.5),
                Delta(id="dt", a="in1"),
                Change(id="ch", a="in1"),
                Biquad(id="bq", a="in1", b0=1.0, b1=0.0, b2=0.0, a1=0.0, a2=0.0),
                SVF(id="svf", a="in1", freq="freq", q=0.707, mode="lp"),
                OnePole(id="opn", a="in1", coeff=0.5),
                DCBlock(id="dc", a="in1"),
                Allpass(id="ap", a="in1", coeff=0.5),
                SinOsc(id="sosc", freq="freq"),
                TriOsc(id="tosc", freq="freq"),
                SawOsc(id="swosc", freq="freq"),
                PulseOsc(id="posc", freq="freq", width=0.5),
                SampleHold(id="sh", a="in1", trig=0.0),
                Latch(id="la", a="in1", trig=0.0),
                Accum(id="ac", incr=1.0, reset=0.0),
                Counter(id="ct", trig=0.0, max=16.0),
                Buffer(id="buf", size=1024),
                BufRead(id="brd", buffer="buf", index="half"),
                BufRead(id="brl", buffer="buf", index="half", interp="linear"),
                BufRead(id="brc", buffer="buf", index="half", interp="cubic"),
                BufWrite(id="bwr", buffer="buf", index="half", value="in1"),
                BufSize(id="bsz", buffer="buf"),
                RateDiv(id="ratediv", a="in1", divisor=4.0),
                Scale(
                    id="scl", a="in1", in_lo=-1.0, in_hi=1.0, out_lo=0.0, out_hi=10.0
                ),
                SmoothParam(id="smp", a="in1", coeff=0.99),
                Peek(id="peek_n", a="in1"),
            ],
        )
        self._compile_check(g)


class TestLICM:
    """Verify loop-invariant code motion."""

    def test_param_derived_hoisted(self) -> None:
        """A node that depends only on a param is hoisted before the loop."""
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="r")],
            params=[Param(name="coeff", default=0.5)],
            nodes=[
                BinOp(id="inv", op="sub", a=1.0, b="coeff"),
                BinOp(id="r", op="mul", a="in1", b="inv"),
            ],
        )
        code = compile_graph(g)
        inv_pos = code.index("float inv =")
        loop_pos = code.index("for (int i")
        assert inv_pos < loop_pos, "param-derived node should be hoisted before loop"

    def test_input_dependent_in_loop(self) -> None:
        """A node referencing an audio input stays inside the loop."""
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="r")],
            params=[Param(name="gain", default=1.0)],
            nodes=[
                BinOp(id="r", op="mul", a="in1", b="gain"),
            ],
        )
        code = compile_graph(g)
        r_pos = code.index("float r =")
        loop_pos = code.index("for (int i")
        assert r_pos > loop_pos, "input-dependent node should be inside loop"

    def test_constant_hoisted(self) -> None:
        """A Constant node is hoisted before the loop."""
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="r")],
            nodes=[
                Constant(id="k", value=42.0),
                BinOp(id="r", op="mul", a="in1", b="k"),
            ],
        )
        code = compile_graph(g)
        k_pos = code.index("float k =")
        loop_pos = code.index("for (int i")
        assert k_pos < loop_pos, "constant should be hoisted before loop"

    def test_chain_hoisted(self) -> None:
        """A chain of param-only nodes are all hoisted before the loop."""
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="r")],
            params=[Param(name="freq", default=440.0)],
            nodes=[
                BinOp(id="a", op="div", a="freq", b=44100.0),
                BinOp(id="b", op="mul", a="a", b=6.28),
                BinOp(id="r", op="mul", a="in1", b="b"),
            ],
        )
        code = compile_graph(g)
        loop_pos = code.index("for (int i")
        a_pos = code.index("float a =")
        b_pos = code.index("float b =")
        assert a_pos < loop_pos, "first chain node should be hoisted"
        assert b_pos < loop_pos, "second chain node should be hoisted"

    def test_stateful_never_hoisted(self) -> None:
        """Stateful nodes always stay in the loop, even with literal args."""
        g = Graph(
            name="test",
            outputs=[AudioOutput(id="out1", source="p")],
            nodes=[
                Phasor(id="p", freq=440.0),
            ],
        )
        code = compile_graph(g)
        p_pos = code.index("float p =")
        loop_pos = code.index("for (int i")
        assert p_pos > loop_pos, "stateful node should stay in loop"

    def test_mixed_graph(self) -> None:
        """Some nodes hoisted, others remain in loop."""
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="result")],
            params=[Param(name="coeff", default=0.5)],
            nodes=[
                BinOp(id="inv_coeff", op="sub", a=1.0, b="coeff"),
                History(id="prev", init=0.0, input="result"),
                BinOp(id="dry", op="mul", a="in1", b="inv_coeff"),
                BinOp(id="wet", op="mul", a="prev", b="coeff"),
                BinOp(id="result", op="add", a="dry", b="wet"),
            ],
        )
        code = compile_graph(g)
        loop_pos = code.index("for (int i")
        # inv_coeff depends only on param -- hoisted
        inv_pos = code.index("float inv_coeff =")
        assert inv_pos < loop_pos
        # dry depends on in1 -- in loop
        dry_pos = code.index("float dry =")
        assert dry_pos > loop_pos

    def test_multiline_wrap_hoisted(self) -> None:
        """A Wrap node (multi-line emission) is correctly hoisted with proper indent."""
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="r")],
            params=[Param(name="phase", default=0.5)],
            nodes=[
                Wrap(id="w", a="phase", lo=0.0, hi=1.0),
                BinOp(id="r", op="mul", a="in1", b="w"),
            ],
        )
        code = compile_graph(g)
        loop_pos = code.index("for (int i")
        # All lines of Wrap emission should be before the loop
        assert code.index("w_range") < loop_pos
        assert code.index("w_raw") < loop_pos
        assert code.index("float w =") < loop_pos
        # Hoisted lines should be at 4-space indent (not 8)
        for line in code.splitlines():
            if "w_range" in line and "float" in line:
                assert line.startswith("    ") and not line.startswith("        ")

    def test_multiline_fold_hoisted(self) -> None:
        """A Fold node (multi-line emission with if statement) is correctly hoisted."""
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="r")],
            params=[Param(name="val", default=0.5)],
            nodes=[
                Fold(id="f", a="val", lo=0.0, hi=1.0),
                BinOp(id="r", op="mul", a="in1", b="f"),
            ],
        )
        code = compile_graph(g)
        loop_pos = code.index("for (int i")
        assert code.index("f_range") < loop_pos
        assert code.index("f_t") < loop_pos
        assert code.index("float f =") < loop_pos

    def test_sr_not_invariant(self) -> None:
        """Nodes referencing sr (via stateful nodes like SVF) stay in loop."""
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="f")],
            nodes=[SVF(id="f", a="in1", freq=1000.0, q=0.707, mode="lp")],
        )
        code = compile_graph(g)
        # SVF uses sr internally and is stateful -- stays in loop
        loop_pos = code.index("for (int i")
        f_g_pos = code.index("f_g")
        assert f_g_pos > loop_pos


class TestSIMDHints:
    """Verify SIMD vectorization hints in generated code."""

    def test_restrict_on_io_pointers(self) -> None:
        """I/O pointers use __restrict with correct array unpacking."""
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1"), AudioInput(id="in2")],
            outputs=[
                AudioOutput(id="out1", source="r1"),
                AudioOutput(id="out2", source="r2"),
            ],
            nodes=[
                BinOp(id="r1", op="mul", a="in1", b=1.0),
                BinOp(id="r2", op="mul", a="in2", b=1.0),
            ],
        )
        code = compile_graph(g)
        assert "float* __restrict in1 = ins[0];" in code
        assert "float* __restrict in2 = ins[1];" in code
        assert "float* __restrict out1 = outs[0];" in code
        assert "float* __restrict out2 = outs[1];" in code

    def test_vectorize_pragma_pure_graph(self) -> None:
        """Vectorization pragma present when only pure nodes exist."""
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="r")],
            nodes=[BinOp(id="r", op="mul", a="in1", b=2.0)],
        )
        code = compile_graph(g)
        assert "#pragma clang loop vectorize(enable)" in code
        assert "#pragma GCC ivdep" in code

    def test_no_pragma_with_stateful(self) -> None:
        """No vectorization pragma when stateful nodes exist."""
        g = Graph(
            name="test",
            outputs=[AudioOutput(id="out1", source="p")],
            nodes=[Phasor(id="p", freq=440.0)],
        )
        code = compile_graph(g)
        assert "#pragma clang loop" not in code
        assert "#pragma GCC ivdep" not in code

    @pytest.mark.skipif(not shutil.which("g++"), reason="g++ not available")
    def test_compiles_with_restrict(self) -> None:
        """Generated code with __restrict compiles successfully."""
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="r")],
            params=[Param(name="gain", default=1.0)],
            nodes=[
                BinOp(id="inv", op="sub", a=1.0, b="gain"),
                BinOp(id="r", op="mul", a="in1", b="inv"),
            ],
        )
        _assert_compiles(g)


# ---------------------------------------------------------------------------
# New ops and node types (v0.2)
# ---------------------------------------------------------------------------


class TestNewOpsCodegen:
    """Verify C++ output for new UnaryOp, BinOp, Compare ops and new nodes."""

    @pytest.mark.parametrize(
        "op,expected",
        [
            ("tan", "tanf("),
            ("sinh", "sinhf("),
            ("cosh", "coshf("),
            ("asinh", "asinhf("),
            ("acosh", "acoshf("),
            ("atanh", "atanhf("),
            ("exp2", "exp2f("),
            ("log2", "log2f("),
            ("log10", "log10f("),
            ("trunc", "truncf("),
        ],
    )
    def test_new_unary_func_ops(self, op: str, expected: str) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="x")],
            nodes=[UnaryOp(id="x", op=op, a="in1")],
        )
        code = compile_graph(g)
        assert expected in code

    def test_unary_fract(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="x")],
            nodes=[UnaryOp(id="x", op="fract", a="in1")],
        )
        code = compile_graph(g)
        assert "floorf(" in code

    def test_unary_not(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="x")],
            nodes=[UnaryOp(id="x", op="not", a="in1")],
        )
        code = compile_graph(g)
        assert "== 0.0f" in code

    def test_unary_bool(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="x")],
            nodes=[UnaryOp(id="x", op="bool", a="in1")],
        )
        code = compile_graph(g)
        assert "!= 0.0f" in code

    @pytest.mark.parametrize(
        "op,expected",
        [
            ("atan2", "atan2f("),
            ("hypot", "hypotf("),
        ],
    )
    def test_new_binop_func_ops(self, op: str, expected: str) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="x")],
            nodes=[BinOp(id="x", op=op, a="in1", b=1.0)],
        )
        code = compile_graph(g)
        assert expected in code

    def test_binop_absdiff(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="x")],
            nodes=[BinOp(id="x", op="absdiff", a="in1", b=1.0)],
        )
        code = compile_graph(g)
        assert "fabsf(" in code

    def test_binop_step(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="x")],
            nodes=[BinOp(id="x", op="step", a="in1", b=0.5)],
        )
        code = compile_graph(g)
        assert ">=" in code

    def test_binop_and(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="x")],
            nodes=[BinOp(id="x", op="and", a="in1", b=1.0)],
        )
        code = compile_graph(g)
        assert "&&" in code

    def test_binop_or(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="x")],
            nodes=[BinOp(id="x", op="or", a="in1", b=1.0)],
        )
        code = compile_graph(g)
        assert "||" in code

    def test_binop_xor(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="x")],
            nodes=[BinOp(id="x", op="xor", a="in1", b=1.0)],
        )
        code = compile_graph(g)
        assert "!=" in code

    def test_compare_neq(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="x")],
            nodes=[Compare(id="x", op="neq", a="in1", b=0.0)],
        )
        code = compile_graph(g)
        assert "!=" in code

    def test_pass_node(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="x")],
            nodes=[Pass(id="x", a="in1")],
        )
        code = compile_graph(g)
        assert "float x = in1[i];" in code

    def test_named_constant(self) -> None:
        g = Graph(
            name="test",
            outputs=[AudioOutput(id="out1", source="x")],
            nodes=[NamedConstant(id="x", op="pi")],
        )
        code = compile_graph(g)
        assert "3.14159" in code

    def test_smoothstep(self) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="x")],
            nodes=[Smoothstep(id="x", a="in1", edge0=0.0, edge1=1.0)],
        )
        code = compile_graph(g)
        assert "fminf(fmaxf(" in code
        assert "3.0f" in code

    @pytest.mark.skipif(not shutil.which("g++"), reason="g++ not found")
    def test_new_ops_compile_with_gpp(self) -> None:
        """All new ops produce valid C++ that compiles with g++."""
        g = Graph(
            name="new_ops_test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="ps")],
            nodes=[
                UnaryOp(id="u_tan", op="tan", a="in1"),
                UnaryOp(id="u_sinh", op="sinh", a="in1"),
                UnaryOp(id="u_cosh", op="cosh", a="in1"),
                UnaryOp(id="u_asinh", op="asinh", a="in1"),
                UnaryOp(id="u_acosh", op="acosh", a="in1"),
                UnaryOp(id="u_atanh", op="atanh", a="in1"),
                UnaryOp(id="u_exp2", op="exp2", a="in1"),
                UnaryOp(id="u_log2", op="log2", a="in1"),
                UnaryOp(id="u_log10", op="log10", a="in1"),
                UnaryOp(id="u_fract", op="fract", a="in1"),
                UnaryOp(id="u_trunc", op="trunc", a="in1"),
                UnaryOp(id="u_not", op="not", a="in1"),
                UnaryOp(id="u_bool", op="bool", a="in1"),
                BinOp(id="b_atan2", op="atan2", a="in1", b=1.0),
                BinOp(id="b_hypot", op="hypot", a="in1", b=1.0),
                BinOp(id="b_absdiff", op="absdiff", a="in1", b=1.0),
                BinOp(id="b_step", op="step", a="in1", b=0.5),
                BinOp(id="b_and", op="and", a="in1", b=1.0),
                BinOp(id="b_or", op="or", a="in1", b=1.0),
                BinOp(id="b_xor", op="xor", a="in1", b=1.0),
                Compare(id="c_neq", op="neq", a="in1", b=0.0),
                Pass(id="ps", a="in1"),
                NamedConstant(id="nc_pi", op="pi"),
                Smoothstep(id="ss", a="in1", edge0=0.0, edge1=1.0),
            ],
        )
        _assert_compiles(g)


# ---------------------------------------------------------------------------
# Gate / Selector routing nodes
# ---------------------------------------------------------------------------


class TestGateSelectorCodegen:
    def test_gate_route_codegen(self) -> None:
        g = Graph(
            name="gate_test",
            inputs=[AudioInput(id="in1")],
            outputs=[
                AudioOutput(id="out1", source="go1"),
                AudioOutput(id="out2", source="go2"),
            ],
            nodes=[
                GateRoute(id="gr", a="in1", index=1.0, count=2),
                GateOut(id="go1", gate="gr", channel=1),
                GateOut(id="go2", gate="gr", channel=2),
            ],
        )
        code = compile_graph(g)
        assert "int _gr_idx = (int)" in code
        assert "_gr_idx > 2" in code
        assert "float _gr_val" in code
        assert "_gr_idx == 1" in code
        assert "_gr_idx == 2" in code

    def test_selector_codegen(self) -> None:
        g = Graph(
            name="sel_test",
            inputs=[AudioInput(id="in1"), AudioInput(id="in2")],
            outputs=[AudioOutput(id="out1", source="mux")],
            nodes=[
                Selector(id="mux", index=1.0, inputs=["in1", "in2"]),
            ],
        )
        code = compile_graph(g)
        assert "int _mux_idx = (int)" in code
        assert "_mux_idx > 2" in code
        assert "_mux_idx == 1" in code
        assert "_mux_idx == 2" in code

    @pytest.mark.skipif(not shutil.which("g++"), reason="g++ not found")
    def test_gate_selector_compiles(self) -> None:
        g = Graph(
            name="routing",
            inputs=[AudioInput(id="in1")],
            outputs=[
                AudioOutput(id="out1", source="go1"),
                AudioOutput(id="out2", source="mux"),
            ],
            params=[Param(name="idx", min=0.0, max=3.0, default=1.0)],
            nodes=[
                GateRoute(id="gr", a="in1", index="idx", count=3),
                GateOut(id="go1", gate="gr", channel=1),
                GateOut(id="go2", gate="gr", channel=2),
                GateOut(id="go3", gate="gr", channel=3),
                Selector(id="mux", index="idx", inputs=["go1", "go2", "go3"]),
            ],
        )
        _assert_compiles(g)


# ---------------------------------------------------------------------------
# Slide, SampleRate, convert ops
# ---------------------------------------------------------------------------


class TestSlideCompile:
    def test_slide_codegen(self) -> None:
        g = Graph(
            name="slide_test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="sl")],
            nodes=[Slide(id="sl", a="in1", up=10.0, down=20.0)],
        )
        code = compile_graph(g)
        assert "m_sl_prev" in code
        assert "sl_x" in code
        assert "sl_s" in code
        assert "sl_prev" in code

    @pytest.mark.skipif(not shutil.which("g++"), reason="g++ not found")
    def test_slide_compiles(self) -> None:
        g = Graph(
            name="slide_test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="sl")],
            nodes=[Slide(id="sl", a="in1", up=10.0, down=20.0)],
        )
        _assert_compiles(g)


class TestSampleRateCompile:
    def test_samplerate_codegen(self) -> None:
        g = Graph(
            name="sr_test",
            outputs=[AudioOutput(id="out1", source="sr_node")],
            nodes=[SampleRate(id="sr_node")],
        )
        code = compile_graph(g)
        assert "float sr_node = sr;" in code

    @pytest.mark.skipif(not shutil.which("g++"), reason="g++ not found")
    def test_samplerate_compiles(self) -> None:
        g = Graph(
            name="sr_test",
            outputs=[AudioOutput(id="out1", source="sr_node")],
            nodes=[SampleRate(id="sr_node")],
        )
        _assert_compiles(g)


class TestConvertOpsCompile:
    @pytest.mark.parametrize(
        "op,expected_frag",
        [
            ("mtof", "powf(2.0f"),
            ("ftom", "log2f("),
            ("atodb", "log10f("),
            ("dbtoa", "powf(10.0f"),
        ],
    )
    def test_convert_codegen(self, op: str, expected_frag: str) -> None:
        g = Graph(
            name="conv_test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="conv")],
            nodes=[UnaryOp(id="conv", op=op, a="in1")],
        )
        code = compile_graph(g)
        assert expected_frag in code

    @pytest.mark.parametrize("op", ["mtof", "ftom", "atodb", "dbtoa"])
    @pytest.mark.skipif(not shutil.which("g++"), reason="g++ not found")
    def test_convert_compiles(self, op: str) -> None:
        g = Graph(
            name="conv_test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="conv")],
            nodes=[UnaryOp(id="conv", op=op, a="in1")],
        )
        _assert_compiles(g)


class TestElapsedCompile:
    def test_elapsed_codegen(self) -> None:
        g = Graph(
            name="elapsed_test",
            outputs=[AudioOutput(id="out1", source="el")],
            nodes=[Elapsed(id="el")],
        )
        code = compile_graph(g)
        assert "el_count" in code
        assert "el_count++" in code

    @pytest.mark.skipif(not shutil.which("g++"), reason="g++ not found")
    def test_elapsed_compiles(self) -> None:
        g = Graph(
            name="elapsed_test",
            outputs=[AudioOutput(id="out1", source="el")],
            nodes=[Elapsed(id="el")],
        )
        _assert_compiles(g)


class TestMulAccumCompile:
    def test_mulaccum_codegen(self) -> None:
        g = Graph(
            name="ma_test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="ma")],
            nodes=[MulAccum(id="ma", incr="in1", reset=0.0)],
        )
        code = compile_graph(g)
        assert "ma_prod" in code
        assert "ma_prod *=" in code

    @pytest.mark.skipif(not shutil.which("g++"), reason="g++ not found")
    def test_mulaccum_compiles(self) -> None:
        g = Graph(
            name="ma_test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="ma")],
            nodes=[MulAccum(id="ma", incr="in1", reset=0.0)],
        )
        _assert_compiles(g)


class TestPhasewrapCompile:
    def test_phasewrap_codegen(self) -> None:
        g = Graph(
            name="pw_test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="pw")],
            nodes=[UnaryOp(id="pw", op="phasewrap", a="in1")],
        )
        code = compile_graph(g)
        assert "6.28318530f" in code or "floorf" in code

    @pytest.mark.skipif(not shutil.which("g++"), reason="g++ not found")
    def test_phasewrap_compiles(self) -> None:
        g = Graph(
            name="pw_test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="pw")],
            nodes=[UnaryOp(id="pw", op="phasewrap", a="in1")],
        )
        _assert_compiles(g)


class TestCycleWaveLookupCompile:
    def test_cycle_codegen(self) -> None:
        g = Graph(
            name="cy_test",
            outputs=[AudioOutput(id="out1", source="cy")],
            nodes=[
                Buffer(id="buf", size=1024),
                BufWrite(id="bw", buffer="buf", index=0.0, value=0.0),
                Cycle(id="cy", buffer="buf", phase=0.5),
            ],
        )
        code = compile_graph(g)
        assert "_buf_buf" in code
        assert "floorf" in code

    def test_wave_codegen(self) -> None:
        g = Graph(
            name="wv_test",
            outputs=[AudioOutput(id="out1", source="wv")],
            nodes=[
                Buffer(id="buf", size=1024),
                BufWrite(id="bw", buffer="buf", index=0.0, value=0.0),
                Wave(id="wv", buffer="buf", phase=0.0),
            ],
        )
        code = compile_graph(g)
        assert "_buf_buf" in code

    def test_lookup_codegen(self) -> None:
        g = Graph(
            name="lu_test",
            outputs=[AudioOutput(id="out1", source="lu")],
            nodes=[
                Buffer(id="buf", size=1024),
                BufWrite(id="bw", buffer="buf", index=0.0, value=0.0),
                Lookup(id="lu", buffer="buf", index=0.5),
            ],
        )
        code = compile_graph(g)
        assert "_buf_buf" in code

    @pytest.mark.skipif(not shutil.which("g++"), reason="g++ not found")
    @pytest.mark.parametrize(
        "NodeCls,kwargs",
        [
            (Cycle, {"buffer": "buf", "phase": 0.5}),
            (Wave, {"buffer": "buf", "phase": 0.0}),
            (Lookup, {"buffer": "buf", "index": 0.5}),
        ],
    )
    def test_buffer_variants_compile(self, NodeCls, kwargs) -> None:
        node = NodeCls(id="nd", **kwargs)
        g = Graph(
            name="bufvar_test",
            outputs=[AudioOutput(id="out1", source="nd")],
            nodes=[
                Buffer(id="buf", size=1024),
                BufWrite(id="bw", buffer="buf", index=0.0, value=0.0),
                node,
            ],
        )
        _assert_compiles(g)


class TestBatch3Compile:
    """Codegen and compilation tests for batch 3 operators."""

    def test_reverse_binops_codegen(self) -> None:
        g = Graph(
            name="rev_test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="rsb")],
            nodes=[
                BinOp(id="rsb", op="rsub", a="in1", b=5.0),
                BinOp(id="rdv", op="rdiv", a="in1", b=10.0),
                BinOp(id="rmd", op="rmod", a="in1", b=7.0),
            ],
        )
        code = compile_graph(g)
        assert "5.0f - in1[i]" in code
        assert "10.0f / in1[i]" in code
        assert "fmodf(7.0f, in1[i])" in code

    def test_p_comparison_codegen(self) -> None:
        g = Graph(
            name="pcmp_test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="gtp_n")],
            nodes=[
                BinOp(id="gtp_n", op="gtp", a="in1", b=0.0),
            ],
        )
        code = compile_graph(g)
        assert "? in1[i] : 0.0f" in code

    def test_angle_convert_codegen(self) -> None:
        g = Graph(
            name="angle_test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="deg")],
            nodes=[
                UnaryOp(id="deg", op="degrees", a="in1"),
                UnaryOp(id="rad", op="radians", a="in1"),
            ],
        )
        code = compile_graph(g)
        assert "57.29577951f" in code
        assert "0.01745329f" in code

    def test_sample_ms_convert_codegen(self) -> None:
        g = Graph(
            name="ms_test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="ms2s")],
            nodes=[
                UnaryOp(id="ms2s", op="mstosamps", a="in1"),
                UnaryOp(id="s2ms", op="sampstoms", a="in1"),
            ],
        )
        code = compile_graph(g)
        assert "sr / 1000.0f" in code
        assert "1000.0f / sr" in code

    def test_t60_codegen(self) -> None:
        g = Graph(
            name="t60_test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="t")],
            nodes=[
                UnaryOp(id="t", op="t60", a="in1"),
            ],
        )
        code = compile_graph(g)
        assert "expf(-6.9078f" in code
        assert "* sr" in code

    def test_t60time_codegen(self) -> None:
        g = Graph(
            name="t60time_test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="t")],
            nodes=[
                UnaryOp(id="t", op="t60time", a="in1"),
            ],
        )
        code = compile_graph(g)
        assert "logf(" in code
        assert "-6.9078f" in code
        assert "* sr" in code

    def test_dsp_safety_codegen(self) -> None:
        g = Graph(
            name="safe_test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="fd")],
            nodes=[
                UnaryOp(id="fd", op="fixdenorm", a="in1"),
                UnaryOp(id="fn", op="fixnan", a="in1"),
                UnaryOp(id="isd", op="isdenorm", a="in1"),
                UnaryOp(id="isn", op="isnan", a="in1"),
            ],
        )
        code = compile_graph(g)
        assert "1e-18f" in code

    def test_fast_approx_codegen(self) -> None:
        g = Graph(
            name="fast_test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="fs")],
            nodes=[
                BinOp(id="fp", op="fastpow", a="in1", b=2.0),
                UnaryOp(id="fs", op="fastsin", a="in1"),
                UnaryOp(id="fc", op="fastcos", a="in1"),
                UnaryOp(id="ft", op="fasttan", a="in1"),
                UnaryOp(id="fe", op="fastexp", a="in1"),
            ],
        )
        code = compile_graph(g)
        assert "exp2f" in code
        assert "log2f" in code
        assert "49.3480220f" in code
        assert "12102203.0f" in code

    def test_splat_codegen(self) -> None:
        g = Graph(
            name="splat_test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="br")],
            nodes=[
                Buffer(id="buf", size=1024),
                Splat(id="sp", buffer="buf", index=0.0, value="in1"),
                BufRead(id="br", buffer="buf", index=0.0),
            ],
        )
        code = compile_graph(g)
        assert "+=" in code

    @pytest.mark.skipif(not shutil.which("g++"), reason="g++ not found")
    def test_batch3_all_compile(self) -> None:
        """All batch 3 ops compile with g++."""
        g = Graph(
            name="batch3_all",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="rsb")],
            nodes=[
                Buffer(id="buf", size=1024),
                BinOp(id="rsb", op="rsub", a="in1", b=5.0),
                BinOp(id="rdv", op="rdiv", a="in1", b=10.0),
                BinOp(id="rmd", op="rmod", a="in1", b=7.0),
                BinOp(id="gtp_n", op="gtp", a="in1", b=0.0),
                BinOp(id="ltp_n", op="ltp", a="in1", b=0.0),
                BinOp(id="gtep_n", op="gtep", a="in1", b=0.0),
                BinOp(id="ltep_n", op="ltep", a="in1", b=0.0),
                BinOp(id="eqp_n", op="eqp", a="in1", b=0.0),
                BinOp(id="neqp_n", op="neqp", a="in1", b=0.0),
                BinOp(id="fp", op="fastpow", a="in1", b=2.0),
                UnaryOp(id="deg", op="degrees", a="in1"),
                UnaryOp(id="rad", op="radians", a="in1"),
                UnaryOp(id="ms2s", op="mstosamps", a="in1"),
                UnaryOp(id="s2ms", op="sampstoms", a="in1"),
                UnaryOp(id="t60_n", op="t60", a="in1"),
                UnaryOp(id="t60t", op="t60time", a="in1"),
                UnaryOp(id="fd", op="fixdenorm", a="in1"),
                UnaryOp(id="fn", op="fixnan", a="in1"),
                UnaryOp(id="isd", op="isdenorm", a="in1"),
                UnaryOp(id="isn", op="isnan", a="in1"),
                UnaryOp(id="fs", op="fastsin", a="in1"),
                UnaryOp(id="fc", op="fastcos", a="in1"),
                UnaryOp(id="ft", op="fasttan", a="in1"),
                UnaryOp(id="fe", op="fastexp", a="in1"),
                Splat(id="sp", buffer="buf", index=0.0, value="in1"),
                BufRead(id="br", buffer="buf", index=0.0),
            ],
        )
        _assert_compiles(g)


class TestADSRCompilation:
    """Test ADSR node C++ code generation."""

    def test_adsr_codegen_structure(self) -> None:
        g = Graph(
            name="adsr_test",
            outputs=[AudioOutput(id="out1", source="env")],
            params=[Param(name="gate")],
            nodes=[
                ADSR(
                    id="env",
                    gate="gate",
                    attack=10.0,
                    decay=100.0,
                    sustain=0.7,
                    release=200.0,
                ),
            ],
        )
        code = compile_graph(g)
        # State fields
        assert "int m_env_phase;" in code
        assert "float m_env_output;" in code
        assert "float m_env_ptrig;" in code
        # State load
        assert "int _env_phase = self->m_env_phase;" in code
        assert "float _env_output = self->m_env_output;" in code
        # State save
        assert "self->m_env_phase = _env_phase;" in code
        assert "self->m_env_output = _env_output;" in code
        # Compute -- edge detection and phase logic
        assert "_env_phase = 1;" in code  # attack phase entry
        assert "_env_phase = 4;" in code  # release phase entry
        assert "ADSR env" in code  # block comment

    @pytest.mark.skipif(
        not shutil.which("g++"),
        reason="g++ not found",
    )
    def test_adsr_compiles(self) -> None:
        g = Graph(
            name="adsr_compile",
            outputs=[AudioOutput(id="out1", source="env")],
            params=[Param(name="gate")],
            nodes=[
                ADSR(
                    id="env",
                    gate="gate",
                    attack=10.0,
                    decay=100.0,
                    sustain=0.7,
                    release=200.0,
                ),
            ],
        )
        _assert_compiles(g)

    @pytest.mark.skipif(
        not shutil.which("g++"),
        reason="g++ not found",
    )
    def test_adsr_with_param_refs_compiles(self) -> None:
        g = Graph(
            name="adsr_params",
            outputs=[AudioOutput(id="out1", source="env")],
            params=[
                Param(name="gate"),
                Param(name="atk", min=1.0, max=1000.0, default=10.0),
                Param(name="dec", min=1.0, max=1000.0, default=100.0),
                Param(name="sus", min=0.0, max=1.0, default=0.7),
                Param(name="rel", min=1.0, max=2000.0, default=200.0),
            ],
            nodes=[
                ADSR(
                    id="env",
                    gate="gate",
                    attack="atk",
                    decay="dec",
                    sustain="sus",
                    release="rel",
                ),
            ],
        )
        _assert_compiles(g)


class TestIdentifierNamespaces:
    """Node IDs cannot shadow compiler-generated locals."""

    def test_node_named_like_buffer_helper(self) -> None:
        # `wt_len` once shadowed Buffer wt's length local, so the BufRead
        # clamp compared against the node's value: here 100000 on a 16-sample table.
        g = Graph(
            name="test",
            outputs=[AudioOutput(id="out1", source="br")],
            nodes=[
                Buffer(id="wt", size=16),
                Constant(id="wt_len", value=100000.0),
                BufRead(id="br", buffer="wt", index="wt_len"),
            ],
        )
        code = compile_graph(g)
        assert "if (_br_idx >= _wt_len) _br_idx = _wt_len - 1;" in code
        _assert_compiles(g)

    @pytest.mark.parametrize(
        "ident", ["self", "ins", "outs", "n", "i", "sr", "_x", "_x_len"]
    )
    def test_reserved_ids_rejected(self, ident: str) -> None:
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source=ident)],
            nodes=[BinOp(id=ident, op="mul", a="in1", b=2.0)],
        )
        with pytest.raises(ValueError, match=f"ID '{ident}'"):
            compile_graph(g)

    def test_reserved_param_rejected(self) -> None:
        g = Graph(
            name="test",
            outputs=[AudioOutput(id="out1", source="c")],
            params=[Param(name="n", min=0.0, max=1.0, default=0.5)],
            nodes=[BinOp(id="c", op="mul", a="n", b=2.0)],
        )
        with pytest.raises(ValueError, match="ID 'n'"):
            compile_graph(g)

    def test_helper_suffixes_do_not_collide(self) -> None:
        # With "_out_range" as a suffix, Scale sc and Wrap sc_out both declared _sc_out_range.
        g = Graph(
            name="test",
            inputs=[AudioInput(id="in1")],
            outputs=[AudioOutput(id="out1", source="sc_out")],
            nodes=[
                Scale(id="sc", a="in1"),
                Wrap(id="sc_out", a="sc"),
            ],
        )
        _assert_compiles(g)

    def test_history_member_distinct_from_node_fields(self) -> None:
        # History osc_phase once declared m_osc_phase, as SinOsc osc does.
        g = Graph(
            name="test",
            outputs=[AudioOutput(id="out1", source="osc")],
            nodes=[
                SinOsc(id="osc", freq=440.0),
                History(id="osc_phase", init=0.0, input="osc"),
            ],
        )
        _assert_compiles(g)

    def test_helper_and_field_suffixes_have_no_inner_underscore(self) -> None:
        # "_<id>_<suffix>" and "m_<id>_<suffix>" decode uniquely only if no suffix contains "_".
        src = (
            Path(__file__).resolve().parents[2]
            / "src"
            / "gen_dsp"
            / "graph"
            / "compile"
        )
        text = "\n".join(p.read_text() for p in src.glob("*.py"))
        helpers = re.findall(r"_\{[\w.]+\}_(\w+)", text)
        fields = re.findall(r'_StateField\("_?(\w*)"', text)
        assert helpers and fields
        assert [s for s in helpers + fields if "_" in s] == []

    def test_samplerate_named_sr_and_generated_ids_accepted(self) -> None:
        g = Graph(
            name="test",
            outputs=[AudioOutput(id="out1", source="_mul_0")],
            nodes=[SampleRate(id="sr"), BinOp(id="_mul_0", op="mul", a="sr", b=0.5)],
        )
        _assert_compiles(g)


_LIBRARY = Path(__file__).resolve().parents[2] / "src" / "gen_dsp" / "library"


@pytest.mark.parametrize("path", sorted(_LIBRARY.rglob("*.gdsp")), ids=lambda p: p.stem)
def test_library_graph_compiles_warning_free(path: Path) -> None:
    from gen_dsp.graph.dsl import parse_file

    _assert_compiles(parse_file(path))
