#!/usr/bin/env python3
import os
import sys
import copy
from ir import compile_text, PASSES, run_ir, text_report, json_report, cfg_dot, conflicts_dot

TESTS = [
    {
        "file": "tests/01_arith.fn",
        "name": "test_arith",
        "inputs": [[5], [0], [-10]],
    },
    {
        "file": "tests/02_branch.fn",
        "name": "test_branch",
        "inputs": [[10], [0], [-50]],
    },
    {
        "file": "tests/03_loop.fn",
        "name": "gcd",
        "inputs": [[48, 18], [100, 25], [7, 13]],
    },
    {
        "file": "tests/04_cse_dce.fn",
        "name": "test_cse_dce",
        "inputs": [[3, 4], [10, 2], [0, 5]],
    },
    {
        "file": "tests/05_array.fn",
        "name": "test_array",
        "inputs": [[[1, 2, 3]], [[0, 0, 0, 0]]],
    },
]

def main():
    os.makedirs("examples", exist_ok=True)
    all_passed = True

    print("=" * 80)
    print("ЗАПУСК ТЕСТОВ HW4: ВЕРИФИКАЦИЯ IR, ОПТИМИЗАЦИЙ И РАСКРАСКИ")
    print("=" * 80)

    for t in TESTS:
        fname = t["file"]
        if not os.path.exists(fname):
            continue
        with open(fname, "r", encoding="utf-8") as f:
            src = f.read()

        results, errors = compile_text(src, PASSES)
        if errors:
            print(f"[-] Ошибка в {fname}: {errors}")
            all_passed = False
            continue

        base_name = os.path.splitext(os.path.basename(fname))[0]
        out_base = os.path.join("examples", base_name)

        with open(f"{out_base}.ir.txt", "w", encoding="utf-8") as f:
            f.write(text_report(results, PASSES))
        with open(f"{out_base}.ir.json", "w", encoding="utf-8") as f:
            f.write(json_report(results, PASSES))

        for r in results:
            with open(f"{out_base}.{r['name']}.cfg.dot", "w", encoding="utf-8") as f:
                f.write(cfg_dot(r["name"], r["bb1"]))
            with open(f"{out_base}.{r['name']}.conflicts.dot", "w", encoding="utf-8") as f:
                f.write(conflicts_dot(r["name"], r["g1"], r["col1"]))

        f0 = {r["name"]: r["ir0"] for r in results}
        f1 = {r["name"]: r["ir1"] for r in results}
        target_fn = t["name"]

        test_ok = True
        for inp in t["inputs"]:
            val_before = run_ir(f0, target_fn, copy.deepcopy(inp))
            val_after = run_ir(f1, target_fn, copy.deepcopy(inp))
            if val_before != val_after:
                print(f"  [-] ОШИБКА: {target_fn}({inp}) -> До: {val_before}, После: {val_after}")
                test_ok = False
                all_passed = False

        r0 = results[0]
        m0, m1 = r0["m0"], r0["m1"]
        status = "[OK]" if test_ok else "[FAIL]"
        print(f"\n{status} {base_name} ({target_fn}):")
        print(f"    Инструкции: {m0['instrs']:>2} -> {m1['instrs']:>2} | "
              f"Блоки: {m0['blocks']:>2} -> {m1['blocks']:>2} | "
              f"Временные: {m0['temps']:>2} -> {m1['temps']:>2} | "
              f"Цвета: {m0['colors']:>2} -> {m1['colors']:>2}")

    print("\n" + "=" * 80)
    if all_passed:
        print("[SUCCESS] Все тесты успешно пройдены! Результаты до и после оптимизаций идентичны.")
    else:
        print("[FAILURE] Обнаружены несовпадения в результатах тестов.")
    print("=" * 80)

if __name__ == "__main__":
    main()