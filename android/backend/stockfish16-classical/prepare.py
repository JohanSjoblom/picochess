"""Small, strict source transform for the official sf_16 (68e1e9b) tree."""
from pathlib import Path
import sys

source = Path(sys.argv[1])


def exact(text, a, b):
    if text.count(a) != 1:
        raise ValueError(f"Expected exactly one occurrence of {a}")
    return text.replace(a, b)


options = source / "ucioption.cpp"
contents = options.read_text()
for line in [
    "  o[\"Use NNUE\"]              << Option(true, on_use_NNUE);\n",
    "  o[\"EvalFile\"]              << Option(EvalFileDefaultName, on_eval_file);\n",
    "static void on_use_NNUE(const Option&) { Eval::NNUE::init(); }\n",
    "static void on_eval_file(const Option&) { Eval::NNUE::init(); }\n",
]:
    contents = exact(contents,line,"")
options.write_text(contents)

evaluate = source / "evaluate.cpp"
contents = evaluate.read_text()
start = contents.index("  /// NNUE::init()")
end = contents.index("\n}\n\nnamespace Trace", start)
contents = contents[:start] + """  // Classical-only Android build: do not load or access a network.
  void NNUE::init() { useNNUE = false; }

  void NNUE::verify() {
    sync_cout << "info string classical evaluation enabled" << sync_endl;
  }
""" + contents[end:]
evaluate.write_text(contents)

misc = source / "misc.cpp"
contents = exact(misc.read_text(), '  ss << (to_uci  ? "\\nid author ": " by ")',
                 '  ss << " Classical";\n  ss << (to_uci  ? "\\nid author ": " by ")')
misc.write_text(contents)
