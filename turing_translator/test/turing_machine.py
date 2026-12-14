"""turing_machine.py — исправленный исполнитель МТ (совместим с их API).

Правки относительно присланной версии:
  * восстановлены отступы в run (IndentError);
  * добавлен set_input, который отсутствовал, но вызывается из main.py;
  * лента расширяемая и большая (дом со стеком кадров не влезает в 1000 клеток);
  * головка стартует не на 500, а на настраиваемом смещении head_start;
  * get_output сохранён (двоичный после '#'), для унарного дома есть
    tape_dict() в мосте.
"""

class TuringMachine:
    def __init__(self, config, tape_size=400000, head_start=200000):
        self.config = config
        self.tape_size = tape_size
        self.head_start = head_start
        self.tape = ['_'] * tape_size
        self.head_position = head_start
        self.current_state = config['initial_state']
        self.log = []
        self.max_steps = 10000

    # ---------- ввод ----------

    def set_input(self, data, head_start=None):
        """data — строка символов ленты ИЛИ список аргументов.

        Строка кладётся с позиции head_start (по умолчанию — конструкторский),
        головка становится на её начало. Список int — унарная запись sound-входа:
        $ #a0 #a1 ... #  (a_i единиц, пустой блок = 0).
        """
        if head_start is not None:
            self.head_start = head_start
        if isinstance(data, str):
            chars = list(data)
        else:
            chars = []
            for a in data:
                chars.append('#')
                chars.extend('1' for _ in range(int(a)))
            chars.insert(0, '$')
            chars.append('#')
        pos = self.head_start
        for c in chars:
            self.tape[pos] = c
            pos += 1
        self.head_position = self.head_start
        self.current_state = self.config['initial_state']
        self.log = []

    # ---------- исполнение ----------

    def step(self):
        i = self.head_position
        if i < 0:
            self.tape = ['_'] * self.tape_size + self.tape
            self.head_position += self.tape_size
            i = self.head_position
        if i >= len(self.tape):
            self.tape += ['_'] * self.tape_size
        current_symbol = self.tape[i]
        transition = self.config['transitions'].get((self.current_state, current_symbol))
        if not transition:
            return False
        next_state, write_symbol, move = transition
        self.log.append({
            'step': len(self.log) + 1,
            'current_state': self.current_state,
            'symbol': current_symbol,
            'next_state': next_state,
            'write': write_symbol,
            'move': move,
            'head_pos': self.head_position,
        })
        self.tape[i] = write_symbol
        if move == 'R':
            self.head_position += 1
        elif move == 'L':
            self.head_position -= 1
        self.current_state = next_state
        return True

    def run(self, max_steps=None):
        limit = max_steps if max_steps is not None else self.max_steps
        steps = 0
        while steps < limit:
            if not self.step():
                break
            steps += 1
            if self.current_state == self.config['accept_state']:
                break
        if steps >= limit:
            print('\nПредупреждение: достигнуто максимальное количество шагов!')

    def debug_mode(self):
        while True:
            input('Нажмите Enter для следующего шага...')
            self.step()
            self.print_tape()

    # ---------- чтение результата ----------

    def tape_dict(self):
        """Лента как словарь координат относительно начала входа (blank опущен)."""
        hs = self.head_start
        return {i - hs: c for i, c in enumerate(self.tape) if c != '_'}

    def get_output(self):
        try:
            sep = self.tape.index('#')
        except ValueError:
            return []
        result = []
        for symbol in self.tape[sep + 1:]:
            if symbol == '_':
                break
            result.append(int(symbol))
        result.reverse()
        return result

    def print_commands(self):
        print('\nВсе команды машины Тьюринга:')
        for (state, symbol), (next_state, write, move) in sorted(self.config['transitions'].items()):
            print(f'({state}, {symbol}) → ({write}, {move}, {next_state})')

    def print_tape(self):
        start = max(0, self.head_position - 20)
        end = min(len(self.tape), self.head_position + 20)
        tape_view = ''.join(self.tape[start:end])
        marker = ' ' * (self.head_position - start) + '^'
        print('\nСостояние ленты:')
        print(f'Лента: {tape_view}')
        print(f'Маркер: {marker}')
        print(f'Текущее состояние: {self.current_state}')
        print(f'Позиция головки: {self.head_position}')

    def print_log(self):
        print('\nПодробный лог выполнения:')
        print(f"{'Шаг':<5} | {'Состояние':<15} | {'Символ':<5} | {'Следующее':<15} | "
              f"{'Запись':<5} | {'Движение':<5} | Головка")
        print('-' * 80)
        for s in self.log:
            print(f"{s['step']:<5} | {s['current_state']:<15} | {s['symbol']:<5} | "
                  f"{s['next_state']:<15} | {s['write']:<5} | {s['move']:<5} | {s['head_pos']}")


class TuringMachineGraph:
    def __init__(self, transitions):
        self.graph = {}
        for (state, symbol), (next_state, _, _) in transitions.items():
            self.graph.setdefault(state, {}).setdefault(next_state, []).append(symbol)

    def print_graph(self):
        for state, edges in self.graph.items():
            print(f'Состояние: {state}')
            for next_state, symbols in edges.items():
                print(f"  → {next_state} при символах: {', '.join(symbols)}")
