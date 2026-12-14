# Funny → JVM

## Подготовка

В корне проекта разместить/обновить папку `project` (сохранить уже скопированные `lexer.py`, `parser.py`, `typechecker.py`). Нужны Python 3.9+ и JDK 8+ (`java`, `javac`, `javap`).

```bash
cd project
python3 prepare.py
java -version
```

Скачать официальный runtime из задания:

```bash
curl -fL https://raw.githubusercontent.com/nsu-fit/TVDSL/main/project/runtime/funny-runtime.jar -o runtime/funny-runtime.jar
```

Если JAR отсутствует, runner использует локальную совместимую реализацию `runtime/ImmutableIntArray.java` для автономной проверки. Для сдачи лучше использовать официальный JAR; можно явно указать `--runtime runtime/funny-runtime.jar`.

## T0: frontend

```bash
python3 compiler.py examples/arrays.funny --stage tokens
python3 compiler.py examples/arrays.funny --stage ast
python3 compiler.py examples/arrays.funny --stage desugar
python3 compiler.py examples/arrays.funny --stage types
```

## T1: TAC, CFG, оптимизации

```bash
python3 compiler.py examples/sum.funny --stage ir --no-opt
python3 compiler.py examples/sum.funny --stage ir
python3 compiler.py examples/sum.funny --stage cfg
```

## Финал: компиляция и запуск

```bash
python3 compiler.py examples/arrays.funny --stage compile
javap -c -s build/Main.class
python3 compiler.py examples/arrays.funny --run growarray
python3 compiler.py examples/arrays.funny --run copy --arg '[1,2,3]'
python3 compiler.py examples/arrays.funny --run size
python3 compiler.py examples/sum.funny --run sum --arg 5
python3 compiler.py examples/functions.funny --run pair --arg 4
python3 compiler.py examples/functions.funny --run usepair --arg 4
python3 compiler.py examples/functions.funny --run fact --arg 6
```

Ожидаемые результаты по порядку запуска: `[42, 0, 0, 17]`, `[1, 99, 3]`, `4`, `10`, `[4, 5]`, `9`, `720`.

`--run` компилирует и запускает указанную функцию через внешний Java runner. Для нескольких аргументов повторить `--arg`. Можно задать имя класса `--class-name Example` и каталог вывода `-o build`. По умолчанию оптимизации включены; `--no-opt` выключает их. Без `--stage` и `--run` сохраняется старый режим T0 (вывод типизированного AST).

Проверка ошибок (код завершения ненулевой):

```bash
python3 compiler.py examples/error.funny --stage compile
python3 compiler.py examples/traps.funny --run divzero --arg 0
python3 compiler.py examples/traps.funny --run readbad
python3 compiler.py examples/traps.funny --run writebad
```

## Бонусы

```bash
python3 compiler.py examples/asserts.funny --run check --arg 0
python3 compiler.py examples/asserts.funny --run check --arg 0 --runtime-asserts
python3 compiler.py examples/asserts.funny --run assumption --arg 0 --runtime-asserts
```

Без флага первая команда выводит `0`; две следующие завершаются `AssertionError`. Runtime-проверки поддерживают предикаты без кванторов. `requires`, `ensures`, `invariant` проверяются по типам, но не исполняются и не доказываются.

Для проверки оптимизаций установить Z3 (`brew install z3` на macOS), затем:

```bash
python3 validate.py
```

SMT-LIB сохраняется в `build/smt`. Ожидается `unsat`, `unsat`, `sat` и модель для третьего случая.

## Тесты

```bash
python3 -m unittest discover -s tests -v
```

Отдельно:

```bash
python3 -m unittest discover -s tests -p test_frontend.py -v
python3 -m unittest discover -s tests -p test_backend.py -v
python3 -m unittest discover -s tests -p test_integration.py -v
```

`test_frontend.py` — T0; `test_backend.py` — AST-модели, IR, CFG, реальная JVM с оптимизацией и без; `test_integration.py` — полный путь из текста Funny, включая семантические ошибки. Фактические результаты локальной проверки см. `TEST_RESULTS.md`.
