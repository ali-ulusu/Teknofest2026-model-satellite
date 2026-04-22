import os
import sys
from pathlib import Path


def _ensure_workspace_interpreter() -> None:
    workspace_python = Path(__file__).resolve().parent / "bin" / "python"

    if not workspace_python.exists():
        return

    if Path(sys.executable).absolute() == workspace_python.absolute():
        return

    try:
        import pyqtgraph  # noqa: F401
    except ModuleNotFoundError:
        os.execv(str(workspace_python), [str(workspace_python), __file__, *sys.argv[1:]])


def main() -> int:
    _ensure_workspace_interpreter()

    import pyqtgraph as pg
    from PyQt5.QtWidgets import QApplication

    from gs_app.main_window import MainWindow

    pg.setConfigOptions(antialias=True, foreground="#b9cfe0", background="#0d1821")

    app = QApplication(sys.argv)
    app.setApplicationName("Teknofest2026GroundStation")

    window = MainWindow()
    window.show()

    return app.exec_()


if __name__ == "__main__":
    raise SystemExit(main())
