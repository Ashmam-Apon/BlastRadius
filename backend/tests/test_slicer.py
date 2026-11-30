from __future__ import annotations

from pathlib import Path
import subprocess

from blastradius.schemas import Language
from blastradius.slicer.ast_parser import parse_source
from blastradius.slicer.call_graph import slice_upstream_callers


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    )


def _init_repo(repo_dir: Path) -> None:
    _git(repo_dir, "init")
    _git(repo_dir, "config", "user.email", "test@blastradius.dev")
    _git(repo_dir, "config", "user.name", "BlastRadius Test")


def test_parse_python_and_typescript_symbols_and_calls() -> None:
    py_code = '''
from billing import apply_discount

class OrderService:
    def checkout(self, total: float) -> float:
        return self._finalize(total)

    def _finalize(self, amount: float) -> float:
        return apply_discount(amount)
'''
    parsed_py = parse_source(py_code, "services/order.py", Language.PYTHON)
    assert [s.symbol_id for s in parsed_py.symbols] == [
        "services/order.py::OrderService.checkout",
        "services/order.py::OrderService._finalize",
    ]
    assert parsed_py.symbols[0].signature == "def checkout(self, total: float) -> float"
    assert any(c.callee_name == "_finalize" and c.qualifier == "self" for c in parsed_py.call_sites)
    assert any(c.callee_name == "apply_discount" for c in parsed_py.call_sites)

    ts_code = '''
import { formatPrice } from "./currency";

export function renderTotal(cents: number): string {
  return formatPrice(cents);
}

export const buildSummary = (cents: number): string => {
  return renderTotal(cents);
};
'''
    parsed_ts = parse_source(ts_code, "ui/summary.ts", Language.TYPESCRIPT)
    assert [s.symbol_id for s in parsed_ts.symbols] == [
        "ui/summary.ts::renderTotal",
        "ui/summary.ts::buildSummary",
    ]
    assert any(c.callee_name == "formatPrice" for c in parsed_ts.call_sites)
    assert any(c.callee_name == "renderTotal" for c in parsed_ts.call_sites)


def test_2hop_upstream_slicing_and_excludes_3hop_and_unrelated(tmp_path: Path) -> None:
    _init_repo(tmp_path)

    pricing_v1 = (
        "def compute_discount(rate: float) -> dict:\n"
        '    return {"rate": rate}\n'
        "\n"
        "def unrelated_helper() -> int:\n"
        "    return 42\n"
    )
    checkout_py = (
        "from pricing import compute_discount\n\n"
        "def calculate_total(amount: float, rate: float) -> float:\n"
        "    info = compute_discount(rate)\n"
        '    return amount * (1.0 - info["rate"])\n'
    )
    api_py = (
        "from checkout import calculate_total\n\n"
        "def handle_order(amount: float) -> float:\n"
        "    return calculate_total(amount, 0.1)\n\n"
        "def outer_controller(amount: float) -> float:\n"
        "    return handle_order(amount)\n"
    )

    (tmp_path / "pricing.py").write_text(pricing_v1, encoding="utf-8")
    (tmp_path / "checkout.py").write_text(checkout_py, encoding="utf-8")
    (tmp_path / "api.py").write_text(api_py, encoding="utf-8")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "base")
    _git(tmp_path, "tag", "v1")

    # Introduce a silent behavioral drift in compute_discount (returns None for 0 rate).
    pricing_v2 = (
        "def compute_discount(rate: float) -> dict | None:\n"
        "    if rate <= 0:\n"
        "        return None\n"
        '    return {"rate": rate}\n'
        "\n"
        "def unrelated_helper() -> int:\n"
        "    return 42\n"
    )
    (tmp_path / "pricing.py").write_text(pricing_v2, encoding="utf-8")
    _git(tmp_path, "add", "pricing.py")
    _git(tmp_path, "commit", "-m", "head")
    _git(tmp_path, "tag", "v2")

    sliced = slice_upstream_callers(tmp_path, base_ref="v1", head_ref="v2", max_hops=2)

    node_ids = {n.symbol_id for n in sliced.nodes}
    assert "pricing.py::compute_discount" in node_ids
    assert "checkout.py::calculate_total" in node_ids
    assert "api.py::handle_order" in node_ids
    # 3-hop caller and unrelated unmodified symbol must be excluded.
    assert "api.py::outer_controller" not in node_ids
    assert "pricing.py::unrelated_helper" not in node_ids

    modified_nodes = [n for n in sliced.nodes if n.is_modified]
    assert [n.symbol_id for n in modified_nodes] == ["pricing.py::compute_discount"]

    pair_map = {p.caller.symbol_id: p for p in sliced.pairs}
    assert set(pair_map.keys()) == {
        "checkout.py::calculate_total",
        "api.py::handle_order",
    }
    assert pair_map["checkout.py::calculate_total"].edge.hop_distance == 1
    assert pair_map["api.py::handle_order"].edge.hop_distance == 2
    assert "return None" in pair_map["checkout.py::calculate_total"].unified_diff
    assert 'return {"rate": rate}' in pair_map["checkout.py::calculate_total"].callee_before_code


def test_typescript_cross_file_slicing(tmp_path: Path) -> None:
    _init_repo(tmp_path)

    (tmp_path / "math.ts").write_text(
        "export function parseDiscount(raw: string): number {\n  return Number(raw);\n}\n",
        encoding="utf-8",
    )
    (tmp_path / "cart.ts").write_text(
        'import { parseDiscount } from "./math";\n'
        "export const applyCart = (raw: string): number => {\n"
        "  return 100 - parseDiscount(raw);\n"
        "};\n",
        encoding="utf-8",
    )
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "base")
    _git(tmp_path, "tag", "ts_base")

    (tmp_path / "math.ts").write_text(
        "export function parseDiscount(raw: string): number | null {\n"
        "  if (!raw) return null;\n"
        "  return Number(raw);\n"
        "}\n",
        encoding="utf-8",
    )
    _git(tmp_path, "add", "math.ts")
    _git(tmp_path, "commit", "-m", "head")
    _git(tmp_path, "tag", "ts_head")

    sliced = slice_upstream_callers(tmp_path, base_ref="ts_base", head_ref="ts_head", max_hops=2)
    assert len(sliced.pairs) == 1
    pair = sliced.pairs[0]
    assert pair.callee.symbol_id == "math.ts::parseDiscount"
    assert pair.caller.symbol_id == "cart.ts::applyCart"
    assert pair.edge.hop_distance == 1
