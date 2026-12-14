"""main.py — демонстрация стыковки: sound.json → мост → их TuringMachine.

Цепочка: load_sound_program → sound_bridge.run_sound_json
  (внутри: sound_json_to_ir → tm_translator.compile_program →
   to_tm_config → TuringMachine.set_input/run → слоты дома).

Старый бинарный test_add из прежнего main.py не переносится: их
compile_add был заглушкой, игнорирующей операнды; sound-машина работает
с унарными слотами дома, результат читается как слоты main-кадра.
"""
import json
from sound_bridge import run_sound_json


def load_sound_program(file_path):
    with open(file_path, 'r', encoding='utf-8') as f:
        return json.load(f)


def test_demo1():
    # main: s0=5; s0=f(s0); s1=f(s0)  →  f(x)=x+1  →  [6, 7]
    program = load_sound_program('demo1.sound.json')
    run = run_sound_json(program, [])
    print('состояние:', run.state)
    print('слоты main:', run.slots)
    assert run.ok, 'машина не достигла ACCEPT'
    assert run.slots == [6, 7], f'ожидалось [6, 7], получено {run.slots}'
    print('Тест пройден!')


if __name__ == '__main__':
    test_demo1()
