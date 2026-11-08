# HW04: Промежуточное представление (IR) и оптимизации Funny

## Запуск

```bash
python3 test_runner.py - запуск тестов и проверка эквивалентности исполнения до/после

python3 ir.py path/to/program.fn - компиляция в IR с оптимизациями по умолчанию (const, alg, dce)

python3 ir.py path/to/program.fn --opt all --dot - все оптимизации и генерация .dot графов

python3 ir.py path/to/program.fn --opt none - чистый IR без оптимизаций
```

## Флаги запуска

- `--opt <passes>` — выбор оптимизаций через запятую (`const`, `alg`, `cse`, `dce`), либо `all`, либо `none` (по умолчанию: `const,alg,dce`).
- `--dot` — генерировать CFG (`*.cfg.dot`) и граф конфликтов с раскраской (`*.conflicts.dot`).
- `--out <dir>` — директория для сохранения результатов (по умолчанию рядом с исходником).

## Формат IR (Трёхадресный код)

- `mov dst src` — копирование значения / константы.
- `<add|sub|mul|div> dst src1 src2` — целочисленная арифметика.
- `neg dst src` — унарный минус.
- `aload dst arr idx` — чтение элемента массива `arr[idx]`.
- `astore arr idx val` — запись в массив `arr[idx] = val`.
- `alen dst arr` — получение длины массива `length(arr)`.
- `br <cmp> arg1 arg2 L_true L_false` — условный переход по сравнению (`==`, `!=`, `<`, `<=`, `>`, `>=`).
- `jmp Label` — безусловный переход.
- `call dst1, ... name arg1 ...` — вызов функции.
- `ret arg1, ...` — возврат значений.
- `trap` — аварийная остановка (нарушение assert / деление на 0).