"""双击打开项目内的 SCPrj 工具，或把一个 .scprj 文件拖到此入口。"""
from pathlib import Path
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from desktop import run

if __name__ == "__main__":
    run(sys.argv[1] if len(sys.argv) > 1 else None)
