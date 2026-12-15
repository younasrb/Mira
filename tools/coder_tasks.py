"""15 small Python tasks for measuring Mira's coder.

Each task: the starting files, what you would say, and a reference solution
(used only by `eval_coder.py --validate` to prove the task is fair: the tests
must FAIL before the solution and PASS after it).
"""


def _t(name, task, files, solution):
    return {"id": name, "task": task, "files": files, "solution": solution}


def _test(body, imports):
    return f"import unittest\n{imports}\n\nclass T(unittest.TestCase):\n{body}\n\nif __name__ == '__main__':\n    unittest.main()\n"


TASKS = [
    _t("off_by_one", "sum_to(n) should include n. The test fails, fix it.",
       {"m.py": "def sum_to(n):\n    return sum(range(n))\n",
        "test_m.py": _test("    def test(self):\n        self.assertEqual(sum_to(4), 10)\n        self.assertEqual(sum_to(0), 0)", "from m import sum_to")},
       {"m.py": "def sum_to(n):\n    return sum(range(n + 1))\n"}),
    _t("wrong_operator", "add() gives wrong answers. Fix the bug.",
       {"calc.py": "def add(a, b):\n    return a - b\n",
        "test_calc.py": _test("    def test(self):\n        self.assertEqual(add(2, 3), 5)", "from calc import add")},
       {"calc.py": "def add(a, b):\n    return a + b\n"}),
    _t("none_handling", "first_word crashes when it gets None. Make it return an empty string instead.",
       {"text.py": "def first_word(s):\n    return s.split()[0]\n",
        "test_text.py": _test("    def test(self):\n        self.assertEqual(first_word('hello world'), 'hello')\n        self.assertEqual(first_word(None), '')\n        self.assertEqual(first_word('   '), '')", "from text import first_word")},
       {"text.py": "def first_word(s):\n    if not s or not s.split():\n        return ''\n    return s.split()[0]\n"}),
    _t("implement_from_test", "Implement slugify() in slug.py so the tests pass.",
       {"slug.py": "def slugify(s):\n    raise NotImplementedError\n",
        "test_slug.py": _test("    def test(self):\n        self.assertEqual(slugify('Hello World'), 'hello-world')\n        self.assertEqual(slugify('  A  b  '), 'a-b')\n        self.assertEqual(slugify('Rock & Roll!'), 'rock-roll')", "from slug import slugify")},
       {"slug.py": "import re\n\ndef slugify(s):\n    words = re.findall(r'[a-z0-9]+', s.lower())\n    return '-'.join(words)\n"}),
    _t("syntax_error", "The module will not even import. Fix it.",
       {"greet.py": "def greet(name)\n    return 'Hello, ' + name\n",
        "test_greet.py": _test("    def test(self):\n        self.assertEqual(greet('Ali'), 'Hello, Ali')", "from greet import greet")},
       {"greet.py": "def greet(name):\n    return 'Hello, ' + name\n"}),
    _t("import_error", "Tests fail with an ImportError. Find out why and fix it.",
       {"util.py": "def double(x):\n    return x * 2\n",
        "main.py": "from util import duble\n\ndef run(x):\n    return duble(x)\n",
        "test_main.py": _test("    def test(self):\n        self.assertEqual(run(4), 8)", "from main import run")},
       {"main.py": "from util import double\n\ndef run(x):\n    return double(x)\n"}),
    _t("add_function", "Add a median(values) function to stats.py. It must work for even and odd lengths.",
       {"stats.py": "def mean(values):\n    return sum(values) / len(values)\n",
        "test_stats.py": _test("    def test(self):\n        self.assertEqual(median([3, 1, 2]), 2)\n        self.assertEqual(median([4, 1, 3, 2]), 2.5)", "from stats import median")},
       {"stats.py": "def mean(values):\n    return sum(values) / len(values)\n\ndef median(values):\n    v = sorted(values)\n    n = len(v)\n    mid = n // 2\n    return v[mid] if n % 2 else (v[mid - 1] + v[mid]) / 2\n"}),
    _t("rename_function", "Rename calc() to calculate() everywhere in the project (the tests already use the new name).",
       {"engine.py": "def calc(x):\n    return x * x\n",
        "app.py": "from engine import calc\n\ndef run(x):\n    return calc(x) + 1\n",
        "test_app.py": _test("    def test(self):\n        self.assertEqual(run(3), 10)\n        self.assertEqual(calculate(4), 16)", "from app import run\nfrom engine import calculate")},
       {"engine.py": "def calculate(x):\n    return x * x\n", "app.py": "from engine import calculate\n\ndef run(x):\n    return calculate(x) + 1\n"}),
    _t("palindrome_case", "is_palindrome should ignore case and spaces. It does not.",
       {"pal.py": "def is_palindrome(s):\n    return s == s[::-1]\n",
        "test_pal.py": _test("    def test(self):\n        self.assertTrue(is_palindrome('Never odd or even'))\n        self.assertFalse(is_palindrome('hello'))", "from pal import is_palindrome")},
       {"pal.py": "def is_palindrome(s):\n    t = ''.join(s.lower().split())\n    return t == t[::-1]\n"}),
    _t("keyerror", "count_words raises KeyError. Fix it without changing what it returns.",
       {"wc.py": "def count_words(text):\n    counts = {}\n    for w in text.split():\n        counts[w] += 1\n    return counts\n",
        "test_wc.py": _test("    def test(self):\n        self.assertEqual(count_words('a b a'), {'a': 2, 'b': 1})", "from wc import count_words")},
       {"wc.py": "def count_words(text):\n    counts = {}\n    for w in text.split():\n        counts[w] = counts.get(w, 0) + 1\n    return counts\n"}),
    _t("json_io", "Add save_json(path, obj) and load_json(path) to store.py (UTF-8, keep non-ASCII text readable).",
       {"store.py": "import json\n",
        "test_store.py": _test("    def test(self):\n        import os, tempfile\n        p = os.path.join(tempfile.mkdtemp(), 'a.json')\n        save_json(p, {'name': 'علی', 'n': 1})\n        self.assertEqual(load_json(p), {'name': 'علی', 'n': 1})\n        self.assertIn('علی', open(p, encoding='utf-8').read())", "from store import save_json, load_json")},
       {"store.py": "import json\n\ndef save_json(path, obj):\n    with open(path, 'w', encoding='utf-8') as f:\n        json.dump(obj, f, ensure_ascii=False)\n\ndef load_json(path):\n    with open(path, encoding='utf-8') as f:\n        return json.load(f)\n"}),
    _t("stack_empty", "Stack.pop() on an empty stack must raise EmptyError (define it in stack.py), not IndexError.",
       {"stack.py": "class Stack:\n    def __init__(self):\n        self.items = []\n\n    def push(self, x):\n        self.items.append(x)\n\n    def pop(self):\n        return self.items.pop()\n",
        "test_stack.py": _test("    def test(self):\n        s = Stack(); s.push(1)\n        self.assertEqual(s.pop(), 1)\n        with self.assertRaises(EmptyError):\n            s.pop()", "from stack import Stack, EmptyError")},
       {"stack.py": "class EmptyError(Exception):\n    pass\n\nclass Stack:\n    def __init__(self):\n        self.items = []\n\n    def push(self, x):\n        self.items.append(x)\n\n    def pop(self):\n        if not self.items:\n            raise EmptyError('stack is empty')\n        return self.items.pop()\n"}),
    _t("mutable_default", "Calling add_item twice leaks items between calls. Fix that bug.",
       {"cart.py": "def add_item(item, items=[]):\n    items.append(item)\n    return items\n",
        "test_cart.py": _test("    def test(self):\n        self.assertEqual(add_item('a'), ['a'])\n        self.assertEqual(add_item('b'), ['b'])\n        self.assertEqual(add_item('c', ['x']), ['x', 'c'])", "from cart import add_item")},
       {"cart.py": "def add_item(item, items=None):\n    items = [] if items is None else items\n    items.append(item)\n    return items\n"}),
    _t("top_n", "top_n(items, n) must return the n LARGEST values, biggest first. It returns the smallest.",
       {"rank.py": "def top_n(items, n):\n    return sorted(items)[:n]\n",
        "test_rank.py": _test("    def test(self):\n        self.assertEqual(top_n([5, 1, 9, 3], 2), [9, 5])\n        self.assertEqual(top_n([1], 3), [1])", "from rank import top_n")},
       {"rank.py": "def top_n(items, n):\n    return sorted(items, reverse=True)[:n]\n"}),
    _t("fizzbuzz_order", "fizzbuzz(15) is wrong. Fix the function.",
       {"fb.py": "def fizzbuzz(n):\n    if n % 3 == 0:\n        return 'Fizz'\n    if n % 5 == 0:\n        return 'Buzz'\n    if n % 15 == 0:\n        return 'FizzBuzz'\n    return str(n)\n",
        "test_fb.py": _test("    def test(self):\n        self.assertEqual([fizzbuzz(i) for i in (1, 3, 5, 15)], ['1', 'Fizz', 'Buzz', 'FizzBuzz'])", "from fb import fizzbuzz")},
       {"fb.py": "def fizzbuzz(n):\n    if n % 15 == 0:\n        return 'FizzBuzz'\n    if n % 3 == 0:\n        return 'Fizz'\n    if n % 5 == 0:\n        return 'Buzz'\n    return str(n)\n"}),
]
