"""Cases where Max decides between gen-dsp's code and its docs.

Expected values are Max 9 recordings at 48 kHz from hs2max's probe patch
(https://github.com/shakfu/hs2max, test/data/probe-vectors.json; channel
names given per test). The simulator, constant folder, gen~ transpiler and
C++ emitter must all agree with them.
"""

from __future__ import annotations

import pytest

pytest.importorskip("pydantic")
np = pytest.importorskip("numpy")

from gen_dsp.graph.compile import compile_graph
from gen_dsp.graph.models import (
    AudioInput,
    AudioOutput,
    Constant,
    Graph,
    Phasor,
    Select,
)
from gen_dsp.graph.optimize import constant_fold
from gen_dsp.graph.simulate import simulate
from gen_dsp.graph.transpile import transpile_to_genexpr
from gen_dsp.graph.transpile_eval import eval_genexpr

SR = 48000.0

# switchSignal/gen: switch(ramp, 1, -1), ramp = -4, -3.75, ... (0 at sample 16)
RAMP = np.array([0.25 * t - 4 for t in range(24)], dtype=np.float32)
SWITCH_MAX = [-1.0 if r == 0 else 1.0 for r in RAMP]

# phasorNegative/msp: phasor~ at -sr/4. phasor~ outputs, then advances, as
# Phasor does; gen's phasor leads it by one sample.
PHASOR_NEG_MAX = [0.0, 0.75, 0.5, 0.25] * 4


def _select_graph() -> Graph:
    return Graph(
        name="t",
        inputs=[AudioInput(id="c")],
        outputs=[AudioOutput(id="out1", source="o")],
        nodes=[Select(id="o", cond="c", a=1.0, b=-1.0)],
        sample_rate=SR,
    )


def _phasor_graph() -> Graph:
    return Graph(
        name="t",
        outputs=[AudioOutput(id="out1", source="o")],
        nodes=[Phasor(id="o", freq=-SR / 4)],
        sample_rate=SR,
    )


def test_select_takes_a_where_cond_is_nonzero() -> None:
    r = simulate(_select_graph(), {"c": RAMP}, n_samples=len(RAMP))
    np.testing.assert_array_equal(r.outputs["out1"], SWITCH_MAX)


def test_select_genexpr_takes_a_where_cond_is_nonzero() -> None:
    ev = eval_genexpr(
        transpile_to_genexpr(_select_graph()), {"in1": RAMP}, SR, len(RAMP)
    )
    np.testing.assert_array_equal(ev["out1"], SWITCH_MAX)


@pytest.mark.parametrize(("cond", "want"), [(-0.5, 10.0), (0.0, 20.0)])
def test_select_folds_on_nonzero_cond(cond: float, want: float) -> None:
    g = Graph(
        name="t",
        outputs=[AudioOutput(id="out1", source="r")],
        nodes=[
            Constant(id="cond", value=cond),
            Select(id="r", cond="cond", a=10.0, b=20.0),
        ],
    )
    r = {n.id: n for n in constant_fold(g).nodes}["r"]
    assert isinstance(r, Constant)
    assert r.value == pytest.approx(want)


def test_select_cpp_tests_nonzero() -> None:
    assert "c[i] != 0.0f ? 1.0f : -1.0f" in str(compile_graph(_select_graph()))


def test_phasor_negative_frequency_wraps() -> None:
    r = simulate(_phasor_graph(), n_samples=len(PHASOR_NEG_MAX))
    np.testing.assert_allclose(r.outputs["out1"], PHASOR_NEG_MAX, atol=1e-6)


def test_phasor_genexpr_negative_frequency_wraps() -> None:
    ev = eval_genexpr(
        transpile_to_genexpr(_phasor_graph()), None, SR, len(PHASOR_NEG_MAX)
    )
    np.testing.assert_allclose(ev["out1"], PHASOR_NEG_MAX, atol=1e-6)


def test_phasor_cpp_wraps_negative_phase() -> None:
    assert "else if (_o_phase < 0.0f) _o_phase += 1.0f;" in str(
        compile_graph(_phasor_graph())
    )
