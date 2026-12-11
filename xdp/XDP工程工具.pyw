"""双击打开信捷工程工具，或将 XDP 工程拖到此文件上。"""
from pathlib import Path
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from desktop import run


if __name__ == "__main__":
    run(sys.argv[1] if len(sys.argv) > 1 else None)
