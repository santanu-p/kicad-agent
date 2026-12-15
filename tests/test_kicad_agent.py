"""End-to-end tests: MCP protocol, spec generation, editing, review, export.

Run:  PYTHONPATH=src python3 -m unittest discover -s tests -v
No KiCad installation required (kicad-cli paths are tested for honest
degradation when absent).
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kicad_agent_mcp import sexpr  # noqa: E402
from kicad_agent_mcp.server import call_tool, handle  # noqa: E402
from kicad_agent_mcp.tools import TOOLS  # noqa: E402

SPEC = json.loads((Path(__file__).resolve().parents[1]
                   / "examples" / "led_blink_spec.json").read_text())


def call(name, args=None):
    result = call_tool(name, args or {})
    data = json.loads(result["content"][0]["text"])
    return result, data


class TestSexpr(unittest.TestCase):
    def test_roundtrip(self):
        text = '(kicad_sch (version 20231120) (property "Reference" "R1" (at 1.27 2.54 0)))'
        root = sexpr.parse(text)
        again = sexpr.parse(sexpr.dump_file(root))
        self.assertEqual(sexpr.head(again), "kicad_sch")
        self.assertEqual(sexpr.properties(again), {"Reference": "R1"})

    def test_quoted_escapes(self):
        root = sexpr.parse(r'(gr_text "a \"quoted\" label" (at 0 0))')
        self.assertEqual(str(root[1]), 'a "quoted" label')
        self.assertIn(r'\"quoted\"', sexpr.dump_file(root))

    def test_invalid(self):
        self.assertFalse(sexpr.validate("(kicad_sch (version")["valid"])


class TestMcpProtocol(unittest.TestCase):
    def test_initialize_and_tools_list(self):
        resp = handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                       "params": {"protocolVersion": "2025-06-18"}})
        self.assertEqual(resp["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(resp["result"]["serverInfo"]["name"], "kicad-agent-mcp")
        resp = handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        names = {t["name"] for t in resp["result"]["tools"]}
        self.assertGreaterEqual(len(names), 50)
        for expected in ("design_from_spec", "design_review", "erc_run", "drc_run",
                         "export_gerbers", "manufacturing_package", "search_symbols"):
            self.assertIn(expected, names)
        for t in resp["result"]["tools"]:
            self.assertIn("inputSchema", t)

    def test_prompts_and_resources(self):
        resp = handle({"jsonrpc": "2.0", "id": 3, "method": "prompts/list"})
        self.assertEqual({p["name"] for p in resp["result"]["prompts"]},
                         {"new_board", "design_review", "manufacturing_release"})
        resp = handle({"jsonrpc": "2.0", "id": 4, "method": "resources/read",
                       "params": {"uri": "kicad://workflow"}})
        self.assertIn("design_review", resp["result"]["contents"][0]["text"])

    def test_unknown_tool_is_error_result_not_crash(self):
        result, data = call("nope_tool")
        self.assertTrue(result["isError"])
        self.assertIn("search_tools", data["error"])

    def test_toolset_unload_load(self):
        try:
            call("unload_toolset", {"toolsets": ["export"]})
            result, data = call("export_gerbers", {"pcb": "x", "output_dir": "y"})
            self.assertTrue(result["isError"])
            self.assertIn("load_toolset", data["error"])
        finally:
            call("load_toolset", {"toolsets": ["export"]})


class TestEndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name) / "led"
        result, data = call("design_from_spec",
                            {"spec": SPEC, "output_dir": str(self.dir)})
        self.assertFalse(result["isError"], data)
        self.design = data
        self.sch = data["schematic"]
        self.pcb = data["pcb"]

    def tearDown(self):
        self.tmp.cleanup()

    def test_files_exist_and_parse(self):
        for key in ("project", "schematic", "pcb"):
            self.assertTrue(Path(self.design[key]).exists(), key)
        for path in (self.sch, self.pcb):
            _, data = call("sexpr_validate", {"path": path})
            self.assertTrue(data["valid"], data)

    def test_schematic_and_pcb_summaries(self):
        _, sch = call("schematic_summary", {"path": self.sch})
        self.assertEqual(sch["component_count"], 7)  # 5 parts + 2 power symbols
        self.assertIn("VCC", sch["net_names_from_labels"])
        _, pcb = call("pcb_summary", {"path": self.pcb, "include_pads": True})
        self.assertEqual(pcb["footprint_count"], 9)  # 5 parts + 4 mounting holes
        self.assertTrue(pcb["board_outline"]["present"])
        self.assertEqual(pcb["board_outline"]["width_mm"], 50)
        u1 = next(f for f in pcb["footprints"] if f["reference"] == "U1")
        self.assertTrue(all("abs_x" in p for p in u1["pads"]))

    def test_review_flags_unrouted_then_passes_after_routing(self):
        _, review = call("design_review", {"directory": str(self.dir)})
        self.assertEqual(review["verdict"], "fail")  # unrouted nets, fail-closed
        ses = Path(__file__).parent / "fixtures" / "led_blink.ses"
        result, _ = call("import_ses", {"pcb": self.pcb, "ses": str(ses)})
        self.assertFalse(result["isError"])
        _, review = call("design_review", {"directory": str(self.dir)})
        self.assertEqual(review["verdict"], "pass", review["findings"])

    def test_bom_and_package(self):
        _, bom = call("bom_generate", {"schematic": self.sch})
        self.assertEqual(bom["total_parts"], 5)
        self.assertIn("ATTINY85-20PU", bom["csv"])
        _, pkg = call("manufacturing_package", {"directory": str(self.dir)})
        self.assertTrue(Path(pkg["zip"]).exists())
        self.assertIn("bom.csv", pkg["included"])
        if not pkg["fab_ready"]:
            self.assertTrue(pkg["missing"])  # honest about kicad-cli absence

    def test_editing_tools_and_backups(self):
        _, added = call("add_component",
                        {"path": self.sch, "reference": "R2", "value": "10k",
                         "footprint": "Resistor_SMD:R_0603_1608Metric",
                         "pins": [{"number": "1"}, {"number": "2"}]})
        self.assertEqual(added["added"], "R2")
        self.assertTrue(added["backup"] and Path(added["backup"]).exists())
        call("edit_component", {"path": self.sch, "reference": "R2",
                                "value": "4k7", "fields": {"MPN": "RC0603FR-074K7L"}})
        _, comp = call("get_component", {"path": self.sch, "reference": "R2"})
        self.assertEqual(comp["value"], "4k7")
        self.assertEqual(comp["fields"]["MPN"], "RC0603FR-074K7L")
        call("delete_component", {"path": self.sch, "reference": "R2"})
        result, _ = call("get_component", {"path": self.sch, "reference": "R2"})
        self.assertTrue(result["isError"])

    def test_annotate(self):
        call("add_component", {"path": self.sch, "reference": "C?",
                               "value": "1u", "footprint": "Capacitor_SMD:C_0603_1608Metric"})
        _, data = call("annotate_schematic", {"path": self.sch})
        self.assertEqual(data["count"], 1)
        _, comps = call("list_components", {"path": self.sch})
        refs = {c["reference"] for c in comps["components"]}
        self.assertIn("C2", refs)

    def test_pcb_editing(self):
        call("move_footprint", {"path": self.pcb, "reference": "R1", "x": 120, "y": 115})
        _, fp = call("get_footprint", {"path": self.pcb, "reference": "R1"})
        self.assertEqual((fp["x"], fp["y"]), (120, 115))
        call("add_via", {"path": self.pcb, "net": "GND", "x": 110, "y": 110})
        call("add_silkscreen_text", {"path": self.pcb, "text": "REV B", "x": 125, "y": 105})
        _, pcb = call("pcb_summary", {"path": self.pcb})
        self.assertGreaterEqual(pcb["via_count"], 1)
        self.assertIn("REV B", pcb["silkscreen_texts"])

    def test_erc_drc_honest_without_kicad(self):
        _, data = call("erc_run", {"path": self.sch})
        if data.get("passed") is None:  # no kicad-cli in this environment
            self.assertIn("kicad-cli", data["error"])
        else:
            self.assertIn("findings", data)


class TestSpecValidation(unittest.TestCase):
    def test_bad_spec_rejected(self):
        bad = {"name": "x", "components": [{"reference": "U1", "value": "X",
                                            "pins": [{"number": "1"}]}],
               "nets": [{"name": "VCC", "connections": ["U1.9"]}]}
        _, data = call("validate_spec", {"spec": bad})
        self.assertFalse(data["valid"])
        self.assertTrue(any("U1.9" in e for e in data["errors"]))


class TestLibraries(unittest.TestCase):
    def test_create_symbol_and_footprint(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = str(Path(tmp) / "Agent.kicad_sym")
            _, data = call("create_symbol",
                           {"library_path": lib, "name": "NE555",
                            "pins": [{"number": str(i), "name": f"P{i}"} for i in range(1, 9)],
                            "footprint": "Package_DIP:DIP-8_W7.62mm"})
            self.assertTrue(Path(lib).exists())
            _, found = call("search_symbols", {"query": "NE555", "extra_dirs": [tmp]})
            self.assertEqual(len(found["matches"]), 1)
            pretty = str(Path(tmp) / "Agent.pretty")
            _, data = call("create_footprint",
                           {"library_dir": pretty, "name": "TEST_0603",
                            "pads": [{"number": "1", "x": -0.8, "y": 0, "w": 0.9, "h": 1.0},
                                     {"number": "2", "x": 0.8, "y": 0, "w": 0.9, "h": 1.0}]})
            self.assertTrue(Path(data["path"]).exists())
            _, found = call("search_footprints", {"query": "TEST_0603", "extra_dirs": [tmp]})
            self.assertEqual(len(found["matches"]), 1)


class TestSandbox(unittest.TestCase):
    def test_root_restriction(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["KICAD_MCP_ROOT"] = tmp
            try:
                result, data = call("sexpr_validate", {"path": "/etc/hostname"})
                self.assertTrue(result["isError"])
                self.assertIn("KICAD_MCP_ROOT", data["error"])
            finally:
                del os.environ["KICAD_MCP_ROOT"]


class TestProjectTools(unittest.TestCase):
    def test_create_snapshot_validate(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, data = call("create_project", {"directory": tmp, "name": "demo"})
            self.assertTrue(Path(data["schematic"]).exists())
            _, info = call("project_info", {"path": data["directory"]})
            self.assertEqual(info["pcb"]["board_outline"]["width_mm"], 80)
            _, snap = call("snapshot_project", {"directory": data["directory"],
                                                "label": "before-edit"})
            self.assertTrue(snap["files_copied"])
            _, valid = call("validate_project", {"directory": data["directory"]})
            self.assertTrue(valid["all_valid"])


if __name__ == "__main__":
    unittest.main()


class TestAutorouter(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name) / "led"
        _, data = call("design_from_spec",
                       {"spec": SPEC, "output_dir": str(self.dir)})
        self.pcb = data["pcb"]

    def tearDown(self):
        self.tmp.cleanup()

    def test_export_dsn_structure(self):
        _, data = call("export_dsn", {"pcb": self.pcb, "ignore_nets": ["GND"]})
        dsn = Path(data["dsn"]).read_text()
        for needle in ("(pcb", "(resolution um 10)", "(structure", "(placement",
                       "(library", "(network", "(wiring", "Via[0-1]_800:400_um",
                       "(plane GND", "(net VCC", "U1-8"):
            self.assertIn(needle, dsn)
        self.assertNotIn("(net GND (pins", dsn)  # ignored -> plane only
        self.assertEqual(data["layers"], ["F.Cu", "B.Cu"])

    def test_parse_real_freerouting_ses_fixture(self):
        # Fixture produced by Freerouting 2.6.0 routing our exported DSN.
        from kicad_agent_mcp import specctra
        ses = (Path(__file__).parent / "fixtures" / "led_blink.ses").read_text()
        parsed = specctra.parse_ses(ses)
        self.assertEqual(parsed["nets"], ["LED_A", "LED_DRIVE", "VCC"])
        self.assertGreaterEqual(len(parsed["tracks"]), 10)
        for t in parsed["tracks"]:
            self.assertEqual(t["width"], 0.25)
            self.assertTrue(100 <= t["start"][0] <= 150)
            self.assertTrue(100 <= t["start"][1] <= 140)

    def test_import_ses_makes_review_pass(self):
        ses = Path(__file__).parent / "fixtures" / "led_blink.ses"
        _, data = call("import_ses", {"pcb": self.pcb, "ses": str(ses)})
        self.assertGreaterEqual(data["tracks_imported"], 10)
        _, review_data = call("design_review", {"directory": str(self.dir)})
        self.assertEqual(review_data["verdict"], "pass", review_data["findings"])

    def test_route_autorouter_with_fake_binary(self):
        # Fake freerouting-cli: copies the real SES fixture to the -do path.
        import stat
        fixture = Path(__file__).parent / "fixtures" / "led_blink.ses"
        fake = Path(self.tmp.name) / "freerouting-cli"
        fake.write_text(
            "#!/bin/sh\n"
            "out=''\n"
            "while [ $# -gt 0 ]; do if [ \"$1\" = '-do' ]; then out=\"$2\"; fi; shift; done\n"
            f"cp '{fixture}' \"$out\"\n"
            "echo 'final score: 1000.00 (0 unrouted and 0 violations)'\n")
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        os.environ["FREEROUTING_BIN"] = str(fake)
        try:
            _, status = call("autorouter_status")
            self.assertTrue(status["available"])
            _, data = call("route_autorouter",
                           {"pcb": self.pcb, "ignore_nets": ["GND"]})
        finally:
            del os.environ["FREEROUTING_BIN"]
        self.assertTrue(data["ok"], data)
        self.assertTrue(data["fully_routed"])
        self.assertEqual(data["design_review"]["verdict"], "pass")

    def test_route_autorouter_without_freerouting_is_honest(self):
        from unittest import mock
        from kicad_agent_mcp import freerouting
        with mock.patch.object(freerouting, "detect",
                               return_value={"available": False, "kind": None,
                                             "path": None, "java": None,
                                             "install": ["install it"]}):
            _, data = call("route_autorouter", {"pcb": self.pcb})
        self.assertFalse(data["ok"])
        self.assertTrue(Path(data["dsn"]).exists())  # prepared work kept
        self.assertIn("install", data["freerouting"])


class _FakeVector2:
    def __init__(self, x, y):
        self.x, self.y = x, y

    @classmethod
    def from_xy_mm(cls, x, y):
        return cls(int(x * 1_000_000), int(y * 1_000_000))


class _FakeAngle:
    def __init__(self, degrees=0):
        self.degrees = degrees

    @classmethod
    def from_degrees(cls, d):
        return cls(d)


class _FakeField:
    def __init__(self, value):
        self.text = type("T", (), {"value": value})()


class _FakeFootprint:
    def __init__(self, ref, x_mm, y_mm):
        self.reference_field = _FakeField(ref)
        self.value_field = _FakeField("10k")
        self.position = _FakeVector2.from_xy_mm(x_mm, y_mm)
        self.orientation = _FakeAngle(0)
        self.locked = False


class _FakeNet:
    def __init__(self, name):
        self.name = name


class _FakeBoard:
    name = "fake.kicad_pcb"

    def __init__(self):
        self.footprints = [_FakeFootprint("R1", 110, 110),
                           _FakeFootprint("U1", 120, 115)]
        self.tracks, self.vias = [], []
        self.commits = []

    def get_footprints(self):
        return list(self.footprints)

    def get_tracks(self):
        return list(self.tracks)

    def get_vias(self):
        return list(self.vias)

    def get_zones(self):
        return []

    def get_nets(self):
        return [_FakeNet("GND"), _FakeNet("VCC")]

    def begin_commit(self):
        return object()

    def push_commit(self, commit, message=""):
        self.commits.append(message)

    def drop_commit(self, commit):
        self.commits.append("DROPPED")

    def update_items(self, items):
        self.updated = list(items)

    def create_items(self, item):
        (self.tracks if type(item).__name__ == "Track" else self.vias).append(item)

    def remove_items(self, items):
        for item in items:
            if item in self.tracks:
                self.tracks.remove(item)
            if item in self.vias:
                self.vias.remove(item)

    def refill_zones(self):
        self.refilled = True

    def get_selection(self):
        return [self.footprints[0]]

    def save(self):
        self.saved = True


def _install_fake_kipy(board):
    import types
    kipy = types.ModuleType("kipy")
    geometry = types.ModuleType("kipy.geometry")
    geometry.Vector2 = _FakeVector2
    geometry.Angle = _FakeAngle
    board_types = types.ModuleType("kipy.board_types")

    class Track:
        pass

    class Via:
        pass

    board_types.Track, board_types.Via = Track, Via
    proto = types.ModuleType("kipy.proto")
    proto_board = types.ModuleType("kipy.proto.board")
    pb2 = types.ModuleType("kipy.proto.board.board_types_pb2")
    pb2.BL_F_Cu, pb2.BL_B_Cu = 3, 34
    proto_board.board_types_pb2 = pb2

    class KiCad:
        def __init__(self, socket_path=None, timeout_ms=5000):
            pass

        def get_version(self):
            return "9.0.0-fake"

        def get_board(self):
            return board

    kipy.KiCad = KiCad
    return {"kipy": kipy, "kipy.geometry": geometry,
            "kipy.board_types": board_types, "kipy.proto": proto,
            "kipy.proto.board": proto_board,
            "kipy.proto.board.board_types_pb2": pb2}


class TestIpc(unittest.TestCase):
    def test_ipc_absent_degrades_honestly(self):
        _, data = call("ipc_board_info")
        if not data.get("connected"):
            self.assertIn("setup", data)
            self.assertTrue(any("kicad-python" in s for s in data["setup"]))

    def test_ipc_live_editing_with_fake_kipy(self):
        from unittest import mock
        board = _FakeBoard()
        with mock.patch.dict(sys.modules, _install_fake_kipy(board)):
            _, info = call("ipc_board_info")
            self.assertTrue(info["connected"])
            self.assertEqual(info["footprints"], 2)
            _, listing = call("ipc_list_footprints")
            self.assertEqual({f["reference"] for f in listing["footprints"]},
                             {"R1", "U1"})
            _, moved = call("ipc_move_footprints",
                            {"moves": [{"reference": "R1", "x": 115.5, "y": 112,
                                        "angle": 90}]})
            self.assertEqual(moved["moved"][0]["to"], [115.5, 112])
            r1 = board.footprints[0]
            self.assertEqual(r1.position.x, 115_500_000)
            self.assertEqual(r1.orientation.degrees, 90)
            _, added = call("ipc_add_track",
                            {"net": "GND", "x1": 110, "y1": 110,
                             "x2": 120, "y2": 110})
            self.assertEqual(len(board.tracks), 1)
            _, via = call("ipc_add_via", {"net": "VCC", "x": 115, "y": 110})
            self.assertEqual(len(board.vias), 1)
            _, removed = call("ipc_remove_tracks", {"net": "GND"})
            self.assertEqual(removed["removed"]["tracks"], 1)
            self.assertEqual(len(board.tracks), 0)
            _, sel = call("ipc_selection")
            self.assertEqual(sel["selected_references"], ["R1"])
            # every mutation was one commit; none dropped
            self.assertNotIn("DROPPED", board.commits)
            self.assertGreaterEqual(len(board.commits), 4)

    def test_ipc_save_requires_confirm(self):
        _, data = call("ipc_save_board", {})
        self.assertFalse(data["saved"])
        self.assertIn("confirm=true", data["warning"])


class TestGeometryUpgrades(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name) / "led"
        _, data = call("design_from_spec", {"spec": SPEC, "output_dir": str(self.dir)})
        self.pcb = data["pcb"]

    def tearDown(self):
        self.tmp.cleanup()

    def test_airwires_count_unrouted_islands(self):
        _, conn = call("connectivity_report", {"pcb": self.pcb})
        # GND connects via dual-layer pour; signal nets are islands
        self.assertGreater(conn["total_airwires"], 0)
        self.assertNotIn("GND", conn["unrouted_nets"])
        self.assertIn("VCC", conn["unrouted_nets"])
        vcc = next(n for n in conn["nets"] if n["net"] == "VCC")
        self.assertEqual(vcc["islands"], 3)
        self.assertTrue(vcc["unconnected_groups"])

    def test_clearance_check_catches_short(self):
        # Route VCC straight through a GND pad area: add track over D1.1 (GND)
        _, summary = call("pcb_summary", {"path": self.pcb, "include_pads": True})
        d1 = next(f for f in summary["footprints"] if f["reference"] == "D1")
        pad = next(p for p in d1["pads"] if p["number"] == "1")
        call("add_track", {"path": self.pcb, "net": "VCC",
                           "x1": pad["abs_x"] - 3, "y1": pad["abs_y"],
                           "x2": pad["abs_x"] + 3, "y2": pad["abs_y"],
                           "width": 0.25, "layer": "F.Cu"})
        _, result = call("clearance_check", {"pcb": self.pcb, "clearance_mm": 0.2})
        self.assertFalse(result["passed"])
        self.assertTrue(any(v["gap_mm"] == 0 for v in result["violations"]))
        _, review_data = call("design_review", {"directory": str(self.dir)})
        self.assertTrue(any(f["rule"] == "PCB-010" and f["severity"] == "error"
                            for f in review_data["findings"]))

    def test_auto_place_improves_wirelength(self):
        # From the generated starting grid (the real workflow)
        _, result = call("auto_place", {"pcb": self.pcb, "dry_run": True})
        self.assertLess(result["wirelength_after_mm"], result["wirelength_before_mm"])
        _, applied = call("auto_place", {"pcb": self.pcb})
        self.assertGreater(applied["applied"], 0)

    def test_render_svg_and_jlcpcb(self):
        out = Path(self.tmp.name) / "preview.svg"
        _, result = call("render_pcb_svg", {"pcb": self.pcb, "output_path": str(out)})
        svg = out.read_text()
        self.assertIn("<svg", svg)
        self.assertIn("U1", svg)
        _, jlc = call("export_jlcpcb", {"directory": str(self.dir)})
        self.assertIn("Comment,Designator,Footprint,LCSC Part Number", jlc["bom_csv"])
        self.assertIn("Designator,Mid X,Mid Y,Layer,Rotation", jlc["cpl_csv"])
        self.assertIn("U1", jlc["cpl_csv"])
        self.assertTrue(jlc["missing_lcsc"])  # flagged, not invented

    def test_footprint_file_real_pads(self):
        # Create a real .kicad_mod via library tool, then use it in a spec
        lib_dir = Path(self.tmp.name) / "lib"
        call("create_footprint", {
            "library_dir": str(lib_dir), "name": "R_Real",
            "pads": [{"number": "1", "x": -0.95, "y": 0, "w": 0.8, "h": 0.95},
                     {"number": "2", "x": 0.95, "y": 0, "w": 0.8, "h": 0.95}]})
        mod = next(Path(self.tmp.name).rglob("*.kicad_mod"))
        spec = {
            "name": "real_pads", "board": {"width_mm": 40, "height_mm": 30},
            "components": [
                {"reference": "R1", "value": "10k", "footprint": "Custom:R_Real",
                 "footprint_file": str(mod),
                 "pins": [{"number": "1"}, {"number": "2"}]},
                {"reference": "J1", "value": "PWR", "footprint": "Conn:2P",
                 "pins": [{"number": "1"}, {"number": "2"}]},
            ],
            "nets": [{"name": "VCC", "connections": ["J1.1", "R1.1"]},
                     {"name": "GND", "connections": ["J1.2", "R1.2"]}],
        }
        _, check = call("validate_spec", {"spec": spec})
        self.assertTrue(check["valid"], check)
        _, design = call("design_from_spec",
                         {"spec": spec, "output_dir": str(Path(self.tmp.name) / "rp")})
        self.assertEqual(design["pad_geometry"]["R1"], "footprint_file")
        _, summary = call("pcb_summary", {"path": design["pcb"], "include_pads": True})
        r1 = next(f for f in summary["footprints"] if f["reference"] == "R1")
        self.assertEqual(r1["pads"][0]["w"], 0.8)  # real geometry, not generic


class TestV04Tools(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name) / "led"
        spec = dict(SPEC)
        spec["net_classes"] = [
            {"name": "Power", "nets": ["VCC"], "track_width_mm": 0.5,
             "clearance_mm": 0.25},
            {"name": "Signal", "patterns": ["LED_*"], "track_width_mm": 0.2,
             "clearance_mm": 0.15},
        ]
        _, data = call("design_from_spec", {"spec": spec, "output_dir": str(self.dir)})
        self.pcb, self.sch = data["pcb"], data["schematic"]
        self.pro = str(self.dir / "led_blink.kicad_pro")

    def tearDown(self):
        self.tmp.cleanup()

    def test_net_classes_roundtrip_and_dsn(self):
        _, result = call("get_net_classes", {"project": self.pro})
        names = {c["name"]: c for c in result["classes"]}
        self.assertEqual(names["Power"]["track_width_mm"], 0.5)
        self.assertEqual(names["Power"]["nets"], ["VCC"])
        self.assertEqual(names["Signal"]["patterns"], ["LED_*"])
        _, dsn = call("export_dsn", {"pcb": self.pcb, "ignore_nets": ["GND"]})
        self.assertEqual(dsn["net_classes"]["Power"], ["VCC"])
        text = Path(dsn["dsn"]).read_text() if "dsn" in dsn else ""
        if text:
            self.assertIn("(class Power VCC", text)
            self.assertIn("(width 500)", text)

    def test_analysis_tools(self):
        _, stats = call("board_statistics", {"pcb": self.pcb})
        self.assertEqual(stats["footprints"], 9)  # 5 parts + 4 mounting holes
        self.assertGreater(stats["airwires"], 0)
        _, erc = call("erc_lite", {"schematic": self.sch})
        self.assertIn(erc["verdict"], ("pass", "warning"))
        _, tree = call("power_tree", {"schematic": self.sch})
        self.assertIn("GND", [r["rail"] for r in tree["rails"]])
        _, netlist = call("schematic_netlist", {"schematic": self.sch})
        self.assertIn("U1.8", netlist["nets"]["VCC"])
        _, lengths = call("net_length_report", {"pcb": self.pcb})
        self.assertTrue(lengths["nets"])
        _, drc = call("drc_lite", {"pcb": self.pcb})
        self.assertFalse(drc["passed"])  # unrouted -> fail-closed

    def test_power_symbols_generated(self):
        _, summary = call("schematic_summary", {"path": self.sch})
        refs = [c["reference"] for c in summary["components"]]
        self.assertTrue(any(r.startswith("#PWR") for r in refs), refs)
        self.assertIn("power:GND", summary["embedded_lib_symbols"])

    def test_pcb_editing_tools(self):
        _, found = call("search_design", {"directory": str(self.dir), "query": "attiny"})
        self.assertTrue(found["hits"])
        _, meas = call("measure", {"pcb": self.pcb, "from": "U1", "to": "J1"})
        self.assertGreater(meas["distance_mm"], 0)
        _, aligned = call("align_footprints",
                          {"pcb": self.pcb, "references": ["R1", "D1", "C1"],
                           "mode": "top", "dry_run": True})
        ys = {pos[1] for pos in aligned["positions"].values()}
        self.assertEqual(len(ys), 1)
        _, fid = call("add_fiducials", {"pcb": self.pcb,
                                        "positions": [[102, 102], [148, 138]]})
        self.assertEqual(len(fid["added"]), 2)
        _, keep = call("add_keepout", {"pcb": self.pcb,
                                       "points": [[100, 100], [110, 100],
                                                  [110, 110], [100, 110]]})
        self.assertTrue(keep["keepout_added"])
        _, renamed = call("rename_net", {"pcb": self.pcb, "old": "LED_A",
                                         "new": "LED_ANODE"})
        self.assertGreater(renamed["renamed"], 0)
        _, nets = call("list_nets", {"path": self.pcb})
        self.assertIn("LED_ANODE", [n["name"] for n in nets["nets"]])

    def test_compare_and_export_json(self):
        other = Path(self.tmp.name) / "led2"
        _, data2 = call("design_from_spec", {"spec": SPEC, "output_dir": str(other)})
        call("move_footprint", {"path": data2["pcb"], "reference": "R1",
                                "x": 130, "y": 130})
        _, diff = call("compare_designs", {"pcb_a": self.pcb, "pcb_b": data2["pcb"]})
        self.assertIn("R1", [m["reference"] for m in diff["footprints_moved"]])
        _, exported = call("export_design_json", {"directory": str(self.dir)})
        spec = exported["spec"]
        self.assertEqual(len(spec["components"]), 5)
        vcc = next(n for n in spec["nets"] if n["name"] == "VCC")
        self.assertIn("U1.8", vcc["connections"])
        self.assertTrue(spec["net_classes"])


class TestV05StackupSpiceHierarchy(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_four_layer_stackup_and_planes(self):
        spec = dict(SPEC)
        spec["board"] = {"width_mm": 50, "height_mm": 40, "layers": 4,
                         "power_plane_net": "VCC"}
        out = Path(self.tmp.name) / "four"
        _, data = call("design_from_spec", {"spec": spec, "output_dir": str(out)})
        self.assertEqual(data["copper_layers"], 4)
        _, stack = call("get_stackup", {"pcb": data["pcb"]})
        self.assertEqual(stack["copper_layers"], 4)
        self.assertEqual([l["name"] for l in stack["layers"]],
                         ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"])
        _, dsn = call("export_dsn", {"pcb": data["pcb"], "ignore_nets": ["GND", "VCC"]})
        text = Path(dsn["dsn"]).read_text()
        self.assertIn("(layer In1.Cu (type power)", text)
        self.assertIn("(plane GND (polygon In1.Cu", text)
        _, conn = call("connectivity_report", {"pcb": data["pcb"]})
        self.assertNotIn("GND", conn["unrouted_nets"])

    def test_set_stackup_and_stitching(self):
        out = Path(self.tmp.name) / "led"
        _, data = call("design_from_spec", {"spec": SPEC, "output_dir": str(out)})
        _, result = call("set_stackup", {"pcb": data["pcb"], "copper_layers": 4})
        self.assertIn("In1.Cu:GND", result["planes_added"])
        _, stack = call("get_stackup", {"pcb": data["pcb"]})
        self.assertEqual(stack["copper_layers"], 4)
        _, stitch = call("add_stitching_vias",
                         {"pcb": data["pcb"], "spacing_mm": 8, "dry_run": True})
        self.assertGreater(stitch["via_count"], 0)
        _, stitch = call("add_stitching_vias",
                         {"pcb": data["pcb"], "spacing_mm": 8})
        self.assertGreater(stitch["vias_added"], 0)
        _, clear = call("clearance_check", {"pcb": data["pcb"], "clearance_mm": 0.2})
        shorts = [v for v in clear["violations"] if v["gap_mm"] <= 0.001]
        self.assertEqual(shorts, [], shorts)

    def test_hierarchy_sheets(self):
        spec = dict(SPEC)
        spec["sheets"] = [{"name": "Power", "components": ["R1", "D1"]}]
        out = Path(self.tmp.name) / "hier"
        _, data = call("design_from_spec", {"spec": spec, "output_dir": str(out)})
        self.assertEqual(data["sheets"], ["Power"])
        self.assertIn("LED_DRIVE", data["crossing_nets"])
        sub = out / "led_blink_Power.kicad_sch"
        self.assertTrue(sub.exists())
        _, root_summary = call("schematic_summary", {"path": data["schematic"]})
        self.assertEqual(len(root_summary["hierarchical_sheets"]), 1)
        _, sub_summary = call("schematic_summary", {"path": str(sub)})
        refs = [c["reference"] for c in sub_summary["components"]]
        self.assertEqual(sorted(refs), ["D1", "R1"])
        kinds = {l["kind"] for l in sub_summary["labels"]}
        self.assertIn("hierarchical_label", kinds)
        self.assertIn("global_label", kinds)  # GND power net

    def test_spice_simulation(self):
        spec = {
            "name": "simtest", "board": {"width_mm": 50, "height_mm": 40},
            "components": [
                {"reference": "V1", "value": "5", "footprint": "Conn:2P",
                 "pins": [{"number": "1"}, {"number": "2"}]},
                {"reference": "R1", "value": "1k", "footprint": "R:0603",
                 "pins": [{"number": "1"}, {"number": "2"}]},
                {"reference": "C1", "value": "1u", "footprint": "C:0603",
                 "pins": [{"number": "1"}, {"number": "2"}]},
                {"reference": "R2", "value": "330", "footprint": "R:0603",
                 "pins": [{"number": "1"}, {"number": "2"}]},
                {"reference": "D1", "value": "LED_RED", "footprint": "LED:0603",
                 "pins": [{"number": "1"}, {"number": "2"}]},
            ],
            "nets": [
                {"name": "VIN", "connections": ["V1.1", "R1.1", "R2.1"]},
                {"name": "GND", "connections": ["V1.2", "C1.2", "D1.2"]},
                {"name": "VOUT", "connections": ["R1.2", "C1.1"]},
                {"name": "LED_A", "connections": ["R2.2", "D1.1"]},
            ]}
        out = Path(self.tmp.name) / "sim"
        _, data = call("design_from_spec", {"spec": spec, "output_dir": str(out)})
        _, op = call("spice_simulate", {"schematic": data["schematic"],
                                        "analysis": {"type": "op"}})
        self.assertAlmostEqual(op["node_voltages"]["VIN"], 5.0, places=3)
        self.assertTrue(1.8 < op["node_voltages"]["LED_A"] < 2.4)  # red LED Vf
        _, tran = call("spice_simulate", {
            "schematic": data["schematic"],
            "sources": {"V1": {"type": "pulse", "v1": 0, "v2": 5,
                               "pw": 0.01, "per": 0.02}},
            "analysis": {"type": "tran", "tstep": 0.0001, "tstop": 0.005},
            "probes": ["VOUT"]})
        self.assertTrue(2.9 < tran["series"]["VOUT"][10] < 3.4)   # tau=1ms
        self.assertGreater(tran["series"]["VOUT"][-1], 4.8)
        _, ac = call("spice_simulate", {
            "schematic": data["schematic"],
            "sources": {"V1": {"type": "ac", "mag": 1}},
            "analysis": {"type": "ac", "fstart": 10, "fstop": 100000},
            "probes": ["VOUT"]})
        near_fc = [m for f, m in zip(ac["freq_hz"], ac["magnitude_db"]["VOUT"])
                   if 140 < f < 180]
        self.assertTrue(near_fc and -3.6 < near_fc[0] < -2.4)     # fc=159Hz
        _, models = call("spice_models", {})
        self.assertIn("1N4148", models["diode_models"])


class TestV06TransistorsTuningPanel(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_bjt_mosfet_switches(self):
        spec = {"name": "sw", "board": {"width_mm": 60, "height_mm": 40},
                "components": [
                    {"reference": "V1", "value": "5", "footprint": "Conn:2P",
                     "pins": [{"number": "1"}, {"number": "2"}]},
                    {"reference": "R1", "value": "10k", "footprint": "R:0603",
                     "pins": [{"number": "1"}, {"number": "2"}]},
                    {"reference": "Q1", "value": "2N3904", "footprint": "Q:SOT23",
                     "pins": [{"number": "1"}, {"number": "2"}, {"number": "3"}]},
                    {"reference": "R2", "value": "1k", "footprint": "R:0603",
                     "pins": [{"number": "1"}, {"number": "2"}]},
                    {"reference": "R3", "value": "100", "footprint": "R:0603",
                     "pins": [{"number": "1"}, {"number": "2"}]},
                    {"reference": "M1", "value": "2N7000", "footprint": "Q:SOT23",
                     "pins": [{"number": "1"}, {"number": "2"}, {"number": "3"}]},
                ],
                "nets": [
                    {"name": "VCC", "connections": ["V1.1", "R1.1", "R2.1", "R3.1", "M1.2"]},
                    {"name": "GND", "connections": ["V1.2", "Q1.3", "M1.3"]},
                    {"name": "BASE", "connections": ["R1.2", "Q1.2"]},
                    {"name": "COLL", "connections": ["R2.2", "Q1.1"]},
                    {"name": "DRAIN", "connections": ["R3.2", "M1.1"]},
                ]}
        out = Path(self.tmp.name) / "sw"
        _, data = call("design_from_spec", {"spec": spec, "output_dir": str(out)})
        _, op = call("spice_simulate", {"schematic": data["schematic"],
                                        "analysis": {"type": "op"}})
        v = op["node_voltages"]
        self.assertTrue(0.6 < v["BASE"] < 0.85)       # Vbe
        self.assertLess(v["COLL"], 0.3)               # BJT saturated
        self.assertLess(v["DRAIN"], 1.5)              # MOSFET on
        _, models = call("spice_models", {})
        self.assertIn("2N3904", models["bjt_models"])
        self.assertIn("2N7000", models["mosfet_models"])

    def test_tune_panel_courtyard_thermal_assembly(self):
        out = Path(self.tmp.name) / "led"
        _, data = call("design_from_spec", {"spec": SPEC, "output_dir": str(out)})
        ses = Path(__file__).parent / "fixtures" / "led_blink.ses"
        call("import_ses", {"pcb": data["pcb"], "ses": str(ses)})
        _, tuned = call("tune_net_length", {"pcb": data["pcb"], "net": "LED_A",
                                            "add_mm": 4})
        self.assertGreater(tuned["added_mm"], 2)
        _, panel = call("panelize", {"pcb": data["pcb"], "rows": 2, "cols": 3})
        self.assertEqual(panel["boards"], 6)
        self.assertTrue(Path(panel["panel"]).exists())
        _, summary = call("pcb_summary", {"path": panel["panel"]})
        self.assertEqual(summary["footprint_count"], 9 * 6)
        _, court = call("courtyard_check", {"pcb": data["pcb"]})
        self.assertIn("overlaps", court)
        _, thermal = call("thermal_vias", {"pcb": data["pcb"], "reference": "U1",
                                           "dry_run": True})
        self.assertGreaterEqual(thermal["via_count"], 0)
        svg_path = Path(self.tmp.name) / "assembly.svg"
        _, drawing = call("assembly_drawing", {"pcb": data["pcb"],
                                               "output_path": str(svg_path)})
        self.assertIn("U1", svg_path.read_text())


class TestV07OpampMonteCarloImpedanceFab(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def _design(self, spec, name):
        out = Path(self.tmp.name) / name
        _, data = call("design_from_spec", {"spec": spec, "output_dir": str(out)})
        return data

    def test_opamp_and_comparator_models(self):
        # non-inverting amp, gain 11, LM358 (Vos 2mV -> OUT ~2.2-0.022)
        spec = {"name": "amp", "board": {"width_mm": 60, "height_mm": 40},
                "components": [
                    {"reference": "V1", "value": "5", "footprint": "Conn:2P",
                     "pins": [{"number": "1"}, {"number": "2"}]},
                    {"reference": "V2", "value": "0.2", "footprint": "Conn:2P",
                     "pins": [{"number": "1"}, {"number": "2"}]},
                    {"reference": "U1", "value": "LM358", "footprint": "SOIC:8",
                     "pins": [{"number": str(i)} for i in range(1, 6)]},
                    {"reference": "R1", "value": "10k", "footprint": "R:0603",
                     "pins": [{"number": "1"}, {"number": "2"}]},
                    {"reference": "R2", "value": "100k", "footprint": "R:0603",
                     "pins": [{"number": "1"}, {"number": "2"}]},
                ],
                "nets": [
                    {"name": "VCC", "connections": ["V1.1", "U1.3"]},
                    {"name": "GND", "connections": ["V1.2", "V2.2", "U1.4", "R1.2"]},
                    {"name": "IN", "connections": ["V2.1", "U1.1"]},
                    {"name": "FB", "connections": ["U1.2", "R1.1", "R2.2"]},
                    {"name": "OUT", "connections": ["U1.5", "R2.1"]},
                ]}
        data = self._design(spec, "amp")
        _, op = call("spice_simulate", {"schematic": data["schematic"],
                                        "analysis": {"type": "op"}})
        self.assertAlmostEqual(op["node_voltages"]["OUT"], 2.18, delta=0.05)
        # saturation: input 1V x gain 11 -> LM358 high rail ~3.5V on 5V
        _, op = call("spice_simulate", {
            "schematic": data["schematic"],
            "sources": {"V2": {"type": "dc", "value": 1}},
            "analysis": {"type": "op"}})
        self.assertTrue(3.2 < op["node_voltages"]["OUT"] < 3.6)
        # AC: gain 11 = 20.8dB at 1kHz, GBW 1MHz -> -3dB near 90kHz
        _, ac = call("spice_simulate", {
            "schematic": data["schematic"],
            "sources": {"V2": {"type": "ac", "mag": 1, "dc": 0.2}},
            "analysis": {"type": "ac", "fstart": 1000, "fstop": 1000000},
            "probes": ["OUT"]})
        self.assertAlmostEqual(ac["magnitude_db"]["OUT"][0], 20.8, delta=0.5)
        self.assertLess(ac["magnitude_db"]["OUT"][-1], 2)
        # LM393 open-collector comparator with pull-up
        spec2 = {"name": "cmp", "board": {"width_mm": 60, "height_mm": 40},
                 "components": [
                     {"reference": "V1", "value": "5", "footprint": "Conn:2P",
                      "pins": [{"number": "1"}, {"number": "2"}]},
                     {"reference": "V2", "value": "1", "footprint": "Conn:2P",
                      "pins": [{"number": "1"}, {"number": "2"}]},
                     {"reference": "V3", "value": "2.5", "footprint": "Conn:2P",
                      "pins": [{"number": "1"}, {"number": "2"}]},
                     {"reference": "U1", "value": "LM393", "footprint": "SOIC:8",
                      "pins": [{"number": str(i)} for i in range(1, 6)]},
                     {"reference": "R1", "value": "10k", "footprint": "R:0603",
                      "pins": [{"number": "1"}, {"number": "2"}]},
                 ],
                 "nets": [
                     {"name": "VCC", "connections": ["V1.1", "U1.3", "R1.1"]},
                     {"name": "GND", "connections": ["V1.2", "V2.2", "V3.2", "U1.4"]},
                     {"name": "IN", "connections": ["V2.1", "U1.1"]},
                     {"name": "REF", "connections": ["V3.1", "U1.2"]},
                     {"name": "OUT", "connections": ["U1.5", "R1.2"]},
                 ]}
        data2 = self._design(spec2, "cmp")
        _, op = call("spice_simulate", {"schematic": data2["schematic"],
                                        "analysis": {"type": "op"}})
        self.assertLess(op["node_voltages"]["OUT"], 0.4)   # sinking low
        _, op = call("spice_simulate", {
            "schematic": data2["schematic"],
            "sources": {"V2": {"type": "dc", "value": 4}},
            "analysis": {"type": "op"}})
        self.assertGreater(op["node_voltages"]["OUT"], 4.9)  # released, pulled up
        _, models = call("spice_models", {})
        self.assertIn("LM358", models["opamp_models"])
        self.assertIn("LM393", models["comparator_models"])
        self.assertEqual(models["comparator_models"]["LM393"]["output"],
                         "open_collector")

    def test_monte_carlo_divider(self):
        spec = {"name": "div", "board": {"width_mm": 50, "height_mm": 40},
                "components": [
                    {"reference": "V1", "value": "5", "footprint": "Conn:2P",
                     "pins": [{"number": "1"}, {"number": "2"}]},
                    {"reference": "R1", "value": "10k", "footprint": "R:0603",
                     "pins": [{"number": "1"}, {"number": "2"}]},
                    {"reference": "R2", "value": "10k", "footprint": "R:0603",
                     "pins": [{"number": "1"}, {"number": "2"}]},
                ],
                "nets": [
                    {"name": "VCC", "connections": ["V1.1", "R1.1"]},
                    {"name": "GND", "connections": ["V1.2", "R2.2"]},
                    {"name": "OUT", "connections": ["R1.2", "R2.1"]},
                ]}
        data = self._design(spec, "div")
        # uniform +-5% both: analytic mean 2.5, std ~0.051, bounds 2.375/2.625
        _, mc = call("monte_carlo", {"schematic": data["schematic"],
                                     "probe": "OUT", "runs": 1000, "seed": 42,
                                     "limits": {"min": 2.4, "max": 2.6}})
        self.assertAlmostEqual(mc["nominal"], 2.5, places=3)
        self.assertAlmostEqual(mc["mean"], 2.5, delta=0.01)
        self.assertAlmostEqual(mc["std"], 0.051, delta=0.008)
        self.assertGreaterEqual(mc["min"], 2.375)
        self.assertLessEqual(mc["max"], 2.625)
        self.assertTrue(90 < mc["yield_pct"] < 100)
        _, mc2 = call("monte_carlo", {"schematic": data["schematic"],
                                      "probe": "OUT", "runs": 1000, "seed": 42})
        self.assertEqual(mc["mean"], mc2["mean"])  # deterministic per seed

    def test_impedance_calculator(self):
        # textbook reference: 3mm trace on 1.6mm FR4 (er 4.4) ~ 50 ohm
        _, r = call("impedance_calculator",
                    {"width_mm": 3.0, "height_mm": 1.6, "er": 4.4})
        self.assertAlmostEqual(r["given_width"]["z0_ohm"], 50, delta=3)
        # solve width for 50 ohm on 0.2mm dielectric, then round-trip
        _, r = call("impedance_calculator",
                    {"height_mm": 0.2, "er": 4.4, "target_ohm": 50})
        w = r["for_target_ohm"]["width_mm"]
        self.assertTrue(0.25 < w < 0.45)
        _, r2 = call("impedance_calculator",
                     {"width_mm": w, "height_mm": 0.2, "er": 4.4})
        self.assertAlmostEqual(r2["given_width"]["z0_ohm"], 50, delta=1)
        # differential 100 ohm with 0.2mm gap
        _, r = call("impedance_calculator",
                    {"height_mm": 0.2, "er": 4.4, "spacing_mm": 0.2,
                     "target_diff_ohm": 100})
        self.assertAlmostEqual(r["for_target_diff_ohm"]["z_diff_ohm"], 100,
                               delta=1)
        # stripline narrower than microstrip for same Z0/height class
        _, r = call("impedance_calculator",
                    {"structure": "stripline", "height_mm": 0.4, "er": 4.4,
                     "target_ohm": 50})
        self.assertTrue(0.05 < r["for_target_ohm"]["width_mm"] < 0.25)

    def test_fab_presets(self):
        _, listing = call("list_fab_presets", {})
        self.assertIn("jlcpcb_standard", listing["presets"])
        self.assertIn("pcbway_standard", listing["presets"])
        data = self._design(SPEC, "led")
        pro = str(Path(data["pcb"]).with_suffix(".kicad_pro"))
        _, before = call("get_net_classes", {"project": pro})
        _, dry = call("apply_fab_preset", {"project": pro, "preset": "jlcpcb",
                                           "dry_run": True})
        self.assertTrue(dry["dry_run"])
        _, after_dry = call("get_net_classes", {"project": pro})
        self.assertEqual(before["classes"], after_dry["classes"])
        _, applied = call("apply_fab_preset",
                          {"project": pro, "preset": "jlcpcb_standard",
                           "add_power_class": True})
        self.assertEqual(applied["default_class"]["clearance_mm"], 0.2)
        self.assertEqual(applied["board_rules_minima"]["min_track_width"], 0.127)
        _, classes = call("get_net_classes", {"project": pro})
        names = {c["name"]: c for c in classes["classes"]}
        self.assertIn("Power", names)
        self.assertEqual(names["Power"]["track_width_mm"], 0.6)
        pro_data = json.loads(Path(pro).read_text())
        rules = pro_data["board"]["design_settings"]["rules"]
        self.assertEqual(rules["min_clearance"], 0.127)
        self.assertEqual(rules["min_via_diameter"], 0.45)


class TestV08Engineering(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        spec = {"name": "div", "board": {"width_mm": 40, "height_mm": 30},
                "components": [
                    {"reference": "V1", "value": "5", "footprint": "Conn:2P",
                     "pins": [{"number": "1"}, {"number": "2"}]},
                    {"reference": "R1", "value": "10k",
                     "footprint": "Resistor_SMD:R_0603",
                     "pins": [{"number": "1"}, {"number": "2"}]},
                    {"reference": "R2", "value": "10k",
                     "footprint": "Resistor_SMD:R_0603",
                     "pins": [{"number": "1"}, {"number": "2"}]},
                ],
                "nets": [{"name": "VCC", "connections": ["V1.1", "R1.1"]},
                         {"name": "GND", "connections": ["V1.2", "R2.2"]},
                         {"name": "OUT", "connections": ["R1.2", "R2.1"]}]}
        out = Path(self.tmp.name) / "div"
        _, self.data = call("design_from_spec", {"spec": spec, "output_dir": str(out)})

    def tearDown(self):
        self.tmp.cleanup()

    def test_worst_case_divider(self):
        _, wc = call("worst_case_analysis",
                     {"schematic": self.data["schematic"], "probe": "OUT",
                      "tolerance_pct": 5})
        self.assertAlmostEqual(wc["nominal"], 2.5, places=3)
        self.assertAlmostEqual(wc["worst_low"], 2.375, places=3)
        self.assertAlmostEqual(wc["worst_high"], 2.625, places=3)

    def test_thermal_and_creepage_and_via(self):
        _, thermal = call("thermal_estimate",
                          {"schematic": self.data["schematic"]})
        self.assertEqual(len(thermal["components"]), 2)
        self.assertAlmostEqual(thermal["total_power_w"], 0.00125, places=4)
        _, creep = call("creepage_clearance", {"voltage_v": 230})
        self.assertTrue(2.0 < creep["creepage_mm"] < 2.6)
        _, creep_r = call("creepage_clearance",
                          {"voltage_v": 230, "insulation": "reinforced"})
        self.assertAlmostEqual(creep_r["creepage_mm"],
                               2 * creep["creepage_mm"], places=1)
        _, vias = call("via_check", {"pcb": self.data["pcb"], "current_a": 2})
        self.assertIn("via_types", vias)
        _, sugg = call("drc_suggestions",
                       {"directory": str(Path(self.data["pcb"]).parent)})
        self.assertIn("suggestions", sugg)


class TestV09TempSensitivityPower(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        spec = {"name": "led2", "board": {"width_mm": 40, "height_mm": 30},
                "components": [
                    {"reference": "V1", "value": "5", "footprint": "Conn:2P",
                     "pins": [{"number": "1"}, {"number": "2"}]},
                    {"reference": "R1", "value": "330",
                     "footprint": "Resistor_SMD:R_0603",
                     "pins": [{"number": "1"}, {"number": "2"}]},
                    {"reference": "D1", "value": "LED_RED",
                     "footprint": "LED_SMD:LED_0603",
                     "pins": [{"number": "1"}, {"number": "2"}]},
                    {"reference": "J1", "value": "PWR", "footprint": "Conn:2P",
                     "pins": [{"number": "1"}, {"number": "2"}]},
                ],
                "nets": [{"name": "VCC", "connections": ["V1.1", "R1.1", "J1.1"]},
                         {"name": "GND", "connections": ["V1.2", "D1.2", "J1.2"]},
                         {"name": "LED_A", "connections": ["R1.2", "D1.1"]}]}
        out = Path(self.tmp.name) / "led2"
        _, self.data = call("design_from_spec", {"spec": spec, "output_dir": str(out)})
        self.dir = str(out)

    def tearDown(self):
        self.tmp.cleanup()

    def test_temperature_sweep_led_vf_falls(self):
        _, ts = call("temperature_sweep",
                     {"schematic": self.data["schematic"], "probe": "LED_A",
                      "temps_c": [-40, 25, 125]})
        vals = [s["probe_v"] for s in ts["series"]]
        self.assertGreater(vals[0], vals[1])
        self.assertGreater(vals[1], vals[2])  # Vf falls with temperature

    def test_sensitivity_power_connector(self):
        _, sens = call("sensitivity_analysis",
                       {"schematic": self.data["schematic"], "probe": "LED_A"})
        self.assertEqual(sens["ranking"][0]["reference"], "R1")
        _, budget = call("power_budget",
                         {"schematic": self.data["schematic"],
                          "battery_mah": 2000, "battery_v": 5})
        self.assertTrue(5 < budget["rails"][0]["current_ma"] < 15)
        self.assertGreater(budget["battery"]["runtime_h_est"], 100)
        _, conn = call("connector_check", {"directory": self.dir})
        self.assertEqual(conn["connector_count"], 1)
        self.assertEqual(conn["issues_total"], 0)
        self.assertEqual(conn["connectors"][0]["pinout"]["2"], "GND")


class TestV10Cad3d(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        spec = {"name": "box1", "board": {"width_mm": 60, "height_mm": 40},
                "components": [
                    {"reference": "R1", "value": "10k",
                     "footprint": "Resistor_SMD:R_0805",
                     "pins": [{"number": "1"}, {"number": "2"}]},
                    {"reference": "H1", "value": "M3",
                     "footprint": "MountingHole:MountingHole_3.2mm_M3",
                     "pins": [{"number": "1"}]},
                ],
                "nets": [{"name": "GND", "connections": ["R1.2", "H1.1"]},
                         {"name": "SIG", "connections": ["R1.1"]}]}
        out = Path(self.tmp.name) / "box1"
        _, self.data = call("design_from_spec", {"spec": spec, "output_dir": str(out)})
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_board_stl_and_enclosure(self):
        _, stl = call("export_board_stl",
                      {"pcb": self.data["pcb"],
                       "output": str(self.dir / "board.stl")})
        self.assertEqual(stl["board_mm"], [60.0, 40.0])
        self.assertGreater(stl["triangles"], 12)
        _, enc = call("generate_enclosure",
                      {"pcb": self.data["pcb"],
                       "output_dir": str(self.dir / "enc")})
        params = enc["parameters"]
        self.assertEqual(params["outer_width_mm"], 66.0)
        self.assertEqual(params["outer_depth_mm"], 46.0)
        for key in ("openscad", "freecad_script", "solidcraft_handoff"):
            self.assertTrue(Path(enc["files"][key]).exists(), key)
        import ast
        ast.parse(Path(enc["files"]["freecad_script"]).read_text())

    def test_blender_and_fit_and_status(self):
        _, blender = call("export_blender_scene",
                          {"pcb": self.data["pcb"],
                           "output_dir": str(self.dir / "enc")})
        import ast
        ast.parse(Path(blender["script"]).read_text())
        _, fit = call("enclosure_fit_check",
                      {"pcb": self.data["pcb"], "inner_height_mm": 20})
        self.assertTrue(fit["fits"])
        _, status = call("cad3d_status", {})
        self.assertIn("blender", status["tools"])
        self.assertIn("solidcraft", status["tools"])
        self.assertIn("freecad", status["tools"])


class TestV11CutoutsTemplates(unittest.TestCase):
    def test_templates_create(self):
        _, listing = call("list_templates", {})
        self.assertGreaterEqual(len(listing["templates"]), 6)
        with tempfile.TemporaryDirectory() as td:
            for name in ("led_indicator", "ldo_3v3", "sensor_divider",
                         "mosfet_switch"):
                _, created = call("create_from_template",
                                  {"template": name,
                                   "output_dir": f"{td}/{name}"})
                self.assertTrue(Path(created["pcb"]).exists())

    def test_enclosure_cutouts_and_vents(self):
        with tempfile.TemporaryDirectory() as td:
            spec = {"name": "edge1", "board": {"width_mm": 60, "height_mm": 40},
                    "components": [
                        {"reference": "J1", "value": "PWR",
                         "footprint": "TerminalBlock:TerminalBlock_bornier-2_P5.08mm",
                         "pins": [{"number": "1"}, {"number": "2"}],
                         "position": {"x": 104, "y": 120}},
                        {"reference": "R1", "value": "10k",
                         "footprint": "Resistor_SMD:R_0805",
                         "pins": [{"number": "1"}, {"number": "2"}]},
                    ],
                    "nets": [{"name": "VCC", "connections": ["J1.1", "R1.1"]},
                             {"name": "GND", "connections": ["J1.2", "R1.2"]}]}
            _, data = call("design_from_spec",
                           {"spec": spec, "output_dir": f"{td}/edge1"})
            _, enc = call("generate_enclosure",
                          {"pcb": data["pcb"], "output_dir": f"{td}/enc",
                           "vents": True})
            self.assertTrue(enc["parameters"]["vents"])
            self.assertIn("cutouts", enc["parameters"])
            scad = Path(enc["files"]["openscad"]).read_text()
            self.assertIn("cutouts", scad)


class TestV13StepTemplates(unittest.TestCase):
    def test_step_export_and_new_templates(self):
        _, listing = call("list_templates", {})
        names = [t["name"] for t in listing["templates"]]
        self.assertIn("buck_converter", names)
        self.assertIn("esp32_breakout", names)
        with tempfile.TemporaryDirectory() as td:
            _, created = call("create_from_template",
                              {"template": "buck_converter",
                               "output_dir": f"{td}/buck"})
            _, step = call("export_enclosure_step",
                           {"pcb": created["pcb"],
                            "output": f"{td}/enclosure.step", "vents": True})
            text = Path(step["path"]).read_text()
            self.assertIn("ISO-10303-21", text)
            self.assertIn("MANIFOLD_SOLID_BREP", text)
            self.assertGreater(step["faces"], 100)
            _, enc = call("generate_enclosure",
                          {"pcb": created["pcb"], "output_dir": f"{td}/enc",
                           "lid_style": "snap"})
            self.assertEqual(enc["parameters"]["lid_style"], "snap")


class TestV14Preflight(unittest.TestCase):
    def test_preflight_and_test_points(self):
        with tempfile.TemporaryDirectory() as td:
            _, created = call("create_from_template",
                              {"template": "led_indicator",
                               "output_dir": f"{td}/led"})
            _, pre = call("preflight_check", {"directory": f"{td}/led"})
            self.assertIn(pre["verdict"], ("pass", "fail"))
            self.assertIn("design_review", pre["gates"])
            self.assertIn("bom_health", pre["gates"])
            _, added = call("add_test_points",
                            {"pcb": created["pcb"], "points": [
                                {"net": "VCC", "x": 110, "y": 110},
                                {"net": "GND", "x": 115, "y": 110}]})
            self.assertEqual(len(added["added"]), 2)
            _, labels = call("add_silkscreen_labels",
                             {"pcb": created["pcb"], "labels": [
                                 {"text": "VCC", "x": 110, "y": 108}]})
            self.assertEqual(labels["added"], ["VCC"])


class TestV15DoctorBatch(unittest.TestCase):
    def test_doctor_and_batch(self):
        _, doc = call("doctor", {})
        self.assertTrue(doc["ready"])
        self.assertGreaterEqual(doc["tools"], 131)
        self.assertIn("kicad_cli", doc["optional_software"])
        _, batch = call("batch_call", {"calls": [
            {"tool": "list_templates", "args": {}},
            {"tool": "cad3d_status", "args": {}},
            {"tool": "no_such_tool", "args": {}}]})
        self.assertEqual(batch["succeeded"], 2)
        self.assertEqual(batch["failed"], 1)


class TestV16FootprintCost(unittest.TestCase):
    def test_generate_footprint_and_cost_and_import(self):
        with tempfile.TemporaryDirectory() as td:
            _, fp = call("generate_footprint",
                         {"package": "QFN", "pins": 32,
                          "output": f"{td}/qfn.kicad_mod"})
            self.assertEqual(fp["pads"], 32)
            self.assertIn("footprint", Path(fp["path"]).read_text())
            _, proj = call("create_from_template",
                           {"template": "led_indicator",
                            "output_dir": f"{td}/led"})
            _, cost = call("cost_estimate",
                           {"schematic": proj["schematic"],
                            "prices": {"330": 0.01, "LED_RED": 0.05,
                                       "PWR": 0.2},
                            "pcb_cost_each": 1.5})
            self.assertAlmostEqual(cost["total_each"], 1.76, places=2)
            Path(f"{td}/bom.csv").write_text(
                "reference,mpn,lcsc\nR1,RC0805,C1\nD1,LED1,C2\nJ1,KF301,C3\n")
            _, imported = call("import_bom_csv",
                               {"schematic": proj["schematic"],
                                "csv": f"{td}/bom.csv", "dry_run": False})
            self.assertEqual(len(imported["written"]), 6)
            _, health = call("bom_health", {"schematic": proj["schematic"]})
            self.assertTrue(health["ready_to_order"])


class TestV17Visual(unittest.TestCase):
    def test_visual_check_and_png(self):
        with tempfile.TemporaryDirectory() as td:
            _, proj = call("create_from_template",
                           {"template": "led_indicator",
                            "output_dir": f"{td}/led"})
            _, check = call("visual_check",
                            {"pcb": proj["pcb"], "output_dir": f"{td}/vis"})
            self.assertTrue(Path(check["png"]["path"]).exists())
            self.assertTrue(Path(check["svg"]).exists())
            self.assertEqual(Path(check["png"]["path"]).read_bytes()[:8],
                             b"\x89PNG\r\n\x1a\n")


class TestV18Report(unittest.TestCase):
    def test_design_report_and_schematic_svg(self):
        with tempfile.TemporaryDirectory() as td:
            _, proj = call("create_from_template",
                           {"template": "led_indicator",
                            "output_dir": f"{td}/led"})
            _, svg = call("render_schematic_svg",
                          {"schematic": proj["schematic"],
                           "output": f"{td}/sch.svg"})
            self.assertIn("<svg", Path(svg["path"]).read_text())
            _, rep = call("design_report",
                          {"directory": proj["directory"],
                           "output": f"{td}/report.html"})
            text = Path(rep["path"]).read_text()
            self.assertIn("data:image/png;base64", text)
            self.assertIn("BOM", text)


class TestV19Bringup(unittest.TestCase):
    def test_bringup_and_assembly(self):
        with tempfile.TemporaryDirectory() as td:
            _, proj = call("create_from_template",
                           {"template": "ldo_3v3", "output_dir": f"{td}/ldo"})
            _, plan = call("bringup_plan", {"schematic": proj["schematic"]})
            self.assertTrue(plan["steps"])
            self.assertTrue(any("current-limited" in s for s in plan["steps"]))
            _, guide = call("assembly_guide", {"schematic": proj["schematic"]})
            stages = [o["stage"] for o in guide["order"]]
            self.assertEqual(stages, sorted(stages))


class TestV20Health(unittest.TestCase):
    def test_project_health(self):
        with tempfile.TemporaryDirectory() as td:
            _, proj = call("create_from_template",
                           {"template": "led_indicator",
                            "output_dir": f"{td}/led"})
            _, health = call("project_health",
                             {"directory": proj["directory"]})
            self.assertIn("score", health)
            self.assertTrue(health["next_actions"])


class TestV21RevisionRisk(unittest.TestCase):
    def test_revision_notes_and_risk(self):
        with tempfile.TemporaryDirectory() as td:
            _, proj = call("create_from_template",
                           {"template": "led_indicator",
                            "output_dir": f"{td}/a"})
            import shutil
            shutil.copytree(proj["directory"], f"{td}/b")
            _, notes = call("revision_notes",
                            {"old_directory": proj["directory"],
                             "new_directory": f"{td}/b"})
            self.assertEqual(notes["added"], [])
            _, risks = call("risk_register",
                            {"directory": proj["directory"]})
            self.assertGreaterEqual(risks["count"], 1)


class TestV22ReviewFixes(unittest.TestCase):
    def test_spice_value_parsing(self):
        from kicad_agent_mcp.spice import parse_value
        self.assertEqual(parse_value("1M"), 1e6)
        self.assertEqual(parse_value("1m"), 1e-3)
        self.assertEqual(parse_value("4k7"), 4700)
        self.assertEqual(parse_value("1e3"), 1000)

    def test_writer_tools_marked_mutating(self):
        from kicad_agent_mcp.tools import TOOLS
        for name in ("batch_call", "visual_check", "import_bom_csv",
                     "generate_footprint", "project_health"):
            self.assertTrue(TOOLS[name].mutating, name)

    def test_sandbox_name_traversal(self):
        with tempfile.TemporaryDirectory() as td:
            _, result = call("create_footprint",
                             {"library_dir": f"{td}/lib.pretty",
                              "name": "../../escape",
                              "pads": [{"number": "1", "x": 0, "y": 0}]})
            self.assertTrue(result["path"].startswith(td))

    def test_erc_failed_cli_not_passed(self):
        from unittest import mock
        from kicad_agent_mcp import cli_bridge
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(cli_bridge, "run_cli",
                                   return_value={"ok": False,
                                                 "exit_code": 1}):
                result = cli_bridge.run_check(
                    "erc", Path(f"{td}/x.kicad_sch"),
                    Path(f"{td}/report.json"))
            self.assertFalse(result["passed"])


class TestV24ValidationCoverage(unittest.TestCase):
    def test_type_validation(self):
        from kicad_agent_mcp.server import call_tool as _ct
        result = _ct("move_footprint", {"path": 123, "reference": "U1"})
        self.assertTrue(result["isError"])
        self.assertIn("must be string", result["content"][0]["text"])

    def test_untested_core_tools_smoke(self):
        _, info = call("server_info", {})
        self.assertIn("version", info)
        _, detected = call("detect_kicad", {})
        self.assertIn("kicad_cli", detected)
        _, found = call("search_tools", {"query": "autoroute"})
        self.assertTrue(found["tools"] if "tools" in found else found)
        _, toolsets = call("list_toolsets", {})
        self.assertTrue(toolsets)

    def test_fake_kicad_cli_erc(self):
        import os
        import stat
        with tempfile.TemporaryDirectory() as td:
            fake = Path(td) / "kicad-cli"
            fake.write_text(
                "#!/bin/sh\n"
                "out=''\n"
                "while [ $# -gt 0 ]; do if [ \"$1\" = '-o' ]; then shift; out=\"$1\"; fi; shift; done\n"
                "echo '{\"violations\": []}' > \"$out\"\n"
                "exit 0\n")
            fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
            _, proj = call("create_from_template",
                           {"template": "led_indicator",
                            "output_dir": f"{td}/led"})
            old = os.environ.get("KICAD_CLI")
            os.environ["KICAD_CLI"] = str(fake)
            try:
                _, erc = call("erc_run", {"path": proj["schematic"]})
            finally:
                if old is None:
                    os.environ.pop("KICAD_CLI", None)
                else:
                    os.environ["KICAD_CLI"] = old
            self.assertTrue(erc["passed"])


class TestV26FinalReviewFixes(unittest.TestCase):
    def test_installer_skills_and_write_compose(self):
        import subprocess
        import sys
        with tempfile.TemporaryDirectory() as td:
            result = subprocess.run(
                [sys.executable,
                 str(Path(__file__).parent.parent / "scripts" / "install.py"),
                 "--client",
                 "claude-code", "--write", "--skills", f"{td}/skills"],
                cwd=td, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(Path(td, ".mcp.json").exists())
            self.assertTrue(Path(td, "skills").exists())

    def test_net_class_width_alias(self):
        from kicad_agent_mcp.netclasses import normalize, resolve
        classes = normalize([{"name": "Power", "width_mm": 0.6,
                              "nets": ["VIN"]}])
        self.assertEqual(resolve("VIN", classes)["track_width_mm"], 0.6)

    def test_sheet_name_traversal(self):
        import os
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "root"
            root.mkdir()
            old = os.environ.get("KICAD_MCP_ROOT")
            os.environ["KICAD_MCP_ROOT"] = str(root)
            try:
                spec = {
                    "name": "hier", "board": {"width_mm": 40, "height_mm": 30},
                    "components": [
                        {"reference": "R1", "value": "10k",
                         "footprint": "Resistor_SMD:R_0805",
                         "pins": [{"number": "1", "name": "~"},
                                  {"number": "2", "name": "~"}]}],
                    "nets": [{"name": "GND", "connections": ["R1.2"]}],
                    "sheets": [{"name": "../../../../escape",
                                "components": ["R1"]}],
                }
                call("design_from_spec",
                     {"spec": spec, "output_dir": str(root / "proj")})
            finally:
                if old is None:
                    os.environ.pop("KICAD_MCP_ROOT", None)
                else:
                    os.environ["KICAD_MCP_ROOT"] = old
            self.assertFalse(Path(td, "escape.kicad_sch").exists())
            self.assertFalse(Path(td).parent.joinpath("escape.kicad_sch").exists())


class TestV27Bounds(unittest.TestCase):
    def test_rename_net_scoped_and_no_merge(self):
        import shutil
        with tempfile.TemporaryDirectory() as td:
            pcb = Path(td) / "b.kicad_pcb"
            shutil.copy2("examples/led_blink/led_blink.kicad_pcb", pcb)
            result, _ = call("rename_net", {"pcb": str(pcb), "old": "GND",
                                            "new": "VCC"})
            self.assertTrue(result.get("isError"))  # merge refused

    def test_spice_bounds(self):
        from kicad_agent_mcp.spice import Element, simulate
        els = [Element("V1", ["IN", "0"], source={"type": "dc", "value": 5}),
               Element("R1", ["IN", "OUT"], value=1000),
               Element("R2", ["OUT", "0"], value=1000)]
        for analysis in ({"type": "dc", "source": "V1", "start": 0,
                          "stop": 5, "step": 0},
                         {"type": "ac", "fstart": 0, "fstop": 1000},
                         {"type": "tran", "tstep": -1, "tstop": 1}):
            with self.assertRaises(ValueError):
                simulate(els, analysis, ["OUT"])

    def test_panelize_bounds_and_uuids(self):
        with tempfile.TemporaryDirectory() as td:
            result, _ = call("panelize",
                             {"pcb": "examples/led_blink/led_blink.kicad_pcb",
                              "rows": 0, "cols": 2,
                              "output_path": f"{td}/p.kicad_pcb"})
            self.assertTrue(result.get("isError"))
            _, out = call("panelize",
                       {"pcb": "examples/led_blink/led_blink.kicad_pcb",
                        "rows": 2, "cols": 2,
                        "output_path": f"{td}/p.kicad_pcb"})
            import re
            text = Path(out["panel"]).read_text()
            uuids = re.findall(r'\(uuid "([^"]+)"\)', text)
            self.assertEqual(len(uuids), len(set(uuids)))


class TestV28FinalVerification(unittest.TestCase):
    def test_preflight_schematic_only_fails(self):
        with tempfile.TemporaryDirectory() as td:
            import shutil
            shutil.copy2("examples/led_blink/led_blink.kicad_sch",
                         Path(td) / "only.kicad_sch")
            _, pre = call("preflight_check", {"directory": td})
            self.assertEqual(pre["verdict"], "fail")
            self.assertIn("no_pcb", pre["failed_gates"])

    def test_erc_empty_report_not_pass(self):
        import os
        import stat
        with tempfile.TemporaryDirectory() as td:
            fake = Path(td) / "kicad-cli"
            fake.write_text("#!/bin/sh\n"
                            "out=''\n"
                            "prev=''\n"
                            "for a in \"$@\"; do if [ \"$prev\" = '-o' ]; then out=$a; fi; prev=$a; done\n"
                            "echo '{}' > \"$out\"\n")
            fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
            old = os.environ.get("KICAD_CLI")
            os.environ["KICAD_CLI"] = str(fake)
            try:
                _, res = call("erc_run",
                              {"path": "examples/led_blink/led_blink.kicad_sch"})
            finally:
                if old is None:
                    os.environ.pop("KICAD_CLI", None)
                else:
                    os.environ["KICAD_CLI"] = old
            self.assertFalse(res["passed"])
