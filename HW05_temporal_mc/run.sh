#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
root="$PWD"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
logs="$root/logs/recheck"
mkdir -p "$logs"
summary="$logs/RESULTS.md"
printf '# Результаты Spin\n\n| Модель | Режим | Свойство | Результат | Ожидалось |\n|---|---|---|---|---|\n' > "$summary"
matched=0
total=0
for mode in fixed stall faulty; do
    cd "$work"
    cp "$root/model.pml" model.pml
    case "$mode" in
        stall) sed 's/#define ALLOW_STALL 0/#define ALLOW_STALL 1/' model.pml > new.pml; mv new.pml model.pml ;;
        faulty) sed -e 's/#define ALLOW_BAD_REPLY 0/#define ALLOW_BAD_REPLY 1/' \
                    -e 's/#define ALLOW_UNSOLICITED 0/#define ALLOW_UNSOLICITED 1/' model.pml > new.pml; mv new.pml model.pml ;;
    esac
    mkdir -p "$logs/$mode"
    cp model.pml "$logs/$mode/model.pml"
    spin -a model.pml > "$logs/$mode/generate.txt" 2>&1
    for variant in POR noPOR bitstate; do
        dest="$logs/$mode/$variant"
        mkdir -p "$dest"
        flags=()
        case "$variant" in
            noPOR) flags=(-DNOREDUCE) ;;
            bitstate) flags=(-DBITSTATE) ;;
        esac
        cc -O2 ${flags[@]+"${flags[@]}"} -o pan pan.c > "$dest/compile.txt" 2>&1
        for prop in s1_no_error s2_pending s3_matching_id l1_response l2_recurrence; do
            expected=true
            case "$mode:$prop" in
                faulty:*|stall:l*) expected=false ;;
            esac
            rm -f ./*.trail "$dest/$prop.trail" "$dest/${prop}_trace.txt"
            log="$dest/$prop.txt"
            timer=(-p)
            if [ "$(uname -s)" = Darwin ]; then timer=(-l); elif [ "$(uname -s)" = Linux ]; then timer=(-v); fi
            result=ERROR
            if /usr/bin/time "${timer[@]}" ./pan -a -N "$prop" -c1 -m10000 -w20 > "$log" 2>&1; then
                errors=$(sed -nE 's/.*errors:[[:space:]]*([0-9]+).*/\1/p' "$log" | tail -n 1)
                if [ -n "$errors" ] && [ "$errors" -gt 0 ]; then
                    result=false
                    for trail in ./*.trail; do
                        [ -f "$trail" ] || continue
                        cp "$trail" "$dest/$prop.trail"
                        spin -t -p -g -k "$trail" model.pml > "$dest/${prop}_trace.txt" 2>&1
                        break
                    done
                elif [ "$errors" = 0 ] && ! grep -qiE 'max search depth too small|out of memory|VECTORSZ is too small|search not completed' "$log"; then
                    result=true
                fi
            fi
            total=$((total + 1))
            if [ "$result" = "$expected" ]; then matched=$((matched + 1)); fi
            printf '%s %s %s: %s (expected %s)\n' "$mode" "$variant" "$prop" "$result" "$expected"
            printf '| %s | %s | %s | %s | %s |\n' "$mode" "$variant" "$prop" "$result" "$expected" >> "$summary"
        done
    done
done
printf '\nСовпадений: %s/%s.\n\nBitstate: отсутствие ошибки не доказывает истинность свойства.\n' "$matched" "$total" >> "$summary"
cat "$summary" | tail -n 3
[ "$matched" -eq 45 ]
