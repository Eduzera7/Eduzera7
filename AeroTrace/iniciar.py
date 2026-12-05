"""Ponto de entrada da edição desktop empacotada."""
import sys
import traceback
from pathlib import Path

if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--autoteste":
        report = Path(sys.argv[2])
        try:
            from aerotrace.v3.smoke import run
            run(report)
        except Exception:
            with report.with_suffix(".erro.txt").open("x", encoding="utf-8") as out:
                out.write(traceback.format_exc())
            raise SystemExit(1)
    else:
        from aerotrace.v3.desktop import launch
        launch()

