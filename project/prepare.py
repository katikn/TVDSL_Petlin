"""Copy the three previous homework modules without changing the originals."""
from pathlib import Path
import shutil

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SOURCES = {
    'lexer.py': 'HW01_regex_dfa/lexer.py',
    'parser.py': 'HW02_parsing/parser.py',
    'typechecker.py': 'HW03_types/typechecker.py',
}


def prepare():
    missing = [name for name in SOURCES.values() if not (ROOT / name).is_file()]
    if missing:
        raise SystemExit('Не найдены файлы: ' + ', '.join(missing) +
                         '\nПомести project в корень TVDSL_Petlin.')
    for name, source in SOURCES.items():
        dest = HERE / name
        if dest.exists():
            continue
        if name == 'parser.py':
            text = (ROOT / source).read_text(encoding='utf-8')
            # В HW02 отсутствует импорт Tuple; локальный lexer уже рядом.
            text = text.replace('from typing import List, Optional, Any, Dict, Set\n',
                                'from typing import List, Optional, Any, Dict, Set, Tuple\n')
            text = text.replace('hw01_dir = Path(__file__).resolve().parent.parent / "HW01_regex_dfa"\n'
                                'if str(hw01_dir) not in sys.path:\n'
                                '    sys.path.insert(0, str(hw01_dir))\n', '')
            dest.write_text(text, encoding='utf-8')
        else:
            shutil.copyfile(ROOT / source, dest)
        print('Добавлен', name)


if __name__ == '__main__':
    prepare()
