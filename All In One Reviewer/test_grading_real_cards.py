"""Answers students really type, checked against the keys of real AndyHub cards."""

from __future__ import annotations

from time import perf_counter

import pytest

from grading import (
    accepted_answers,
    grade_enumeration_result,
    grade_problem_answer,
    is_code_blank,
    needed_item_count,
    problem_payload,
)

SUMMARY_KEY = "Sample Size = 5; Mean = 92.4; Variance = 13.3; Std Dev = 3.6"
QUARTILE_KEY = "Q1 = 308750; Q3 = 649000; IQR = 340250; Outlier = 5500000"
LOG_KEY = "sum(1 for line in open('log.txt') if 'ERROR' in line)"


@pytest.mark.parametrize(
    ("answer", "key"),
    [
        ("Yes.", "Yes"),
        ("Yes, it is upper triangular", "Yes"),
        ("no solution.", "No solution"),
        ("The system has no solution", "No solution"),
        ("inconsistent", "No solution"),
        ("infinitely many", "Infinitely many solutions"),
        ("infinite solutions", "Infinitely many solutions"),
        ("y = 2, x = 1", "(1,2)"),
        ("Sample Size=5; Mean=92.4; Variance=13.3; Std Dev=3.6", SUMMARY_KEY),
        ("5, 92.4, 13.3, 3.6", SUMMARY_KEY),
        ("n = 5, mean = 92.4, variance = 13.3, sd = 3.6", SUMMARY_KEY),
        ("Q1 = 308750, Q3 = 649000", "Q1 = 308750; Q3 = 649000"),
        ("Q3 = 649000, Q1 = 308750", "Q1 = 308750; Q3 = 649000"),
        ("Q1 = 308,750; Q3 = 649,000", "Q1 = 308750; Q3 = 649000"),
        ("308750, 649000, 340250, 5500000", QUARTILE_KEY),
        ("308,750, 649,000, 340,250, 5,500,000", QUARTILE_KEY),
        ("0, 1, 0, 1", "[0,1,0,1]"),
        ("$527.00", "527.00"),
        ("₱527", "527.00"),
        ("13.33%", "13.3%"),
        ("42.88", "42.875"),
        ("42.9", "42.875"),
        ("0.6065", "e^-0.5"),
        ("exp(-0.5)", "e^-0.5"),
        ("e^(-0.5)", "e^-0.5"),
        ("2x1 - 3x2 + 1 = 0", "2x₁ - 3x₂ + 1 = 0"),
        ("2x₁ − 3x₂ + 1 = 0", "2x₁ - 3x₂ + 1 = 0"),
        ("0.5", "Scaled value = 0.5"),
        ("0.97", "Gain ≈ 0.970"),
        ("Unfit.", "Unfit"),
        ('sum(1 for line in open("log.txt") if "ERROR" in line)', LOG_KEY),
        ("sudo chmod 640 /etc/network/*.conf", "chmod 640 /etc/network/*.conf"),
        (
            "python3 -m venv devnet_env; source devnet_env/bin/activate",
            "python3 -m venv devnet_env && source devnet_env/bin/activate",
        ),
        ("2·5", "10"),
        ("(y = 2, x = 1)", "(1,2)"),
        ("x = 1, y = 2", "[1 2]"),
        ("2zyx", "2xyz"),
        ("０.6065", "0.6065"),
        ("1/3", "33%"),
        ("x = 2, x = 3", "x=2, x=3"),
        ("Unfit, not fit", "Unfit"),
    ],
)
def test_right_problem_answers_are_accepted(answer, key):
    assert grade_problem_answer(answer, key)


@pytest.mark.parametrize(
    ("answer", "key"),
    [
        ("y = 1, x = 2", "(1,2)"),
        ("x2 = 1, x1 = 2", "(1,2)"),
        ("Q3 = 308750, Q1 = 649000", "Q1 = 308750; Q3 = 649000"),
        ("Mean = 5, n = 92.4, variance = 13.3, sd = 3.6", SUMMARY_KEY),
        ("92.4, 5, 13.3, 3.6", SUMMARY_KEY),
        ("43", "42.875"),
        ("0.61", "e^-0.5"),
        ("4.4", "4"),
        ("0.75", "0.76"),
        ("0.125", "0.126"),
        ("1,2", "12"),
        ("2 2", "4"),
        ("2·5", "25"),
        ("22/5", "4"),
        ("x = 22/5, y = 2", "(4,2)"),
        ("(y=1,x=2)", "(1,2)"),
        ("[y=1 x=2]", "(1,2)"),
        ("Q3 = 308750; Q3 = 649000", "Q1 = 308750; Q3 = 649000"),
        ("x = 1, x = 2", "(1,2)"),
        ("non-invertible", "invertible"),
        ("No solution is not correct", "No solution"),
        ("[[6/3/2,0],[0,1]]", "[[4,0],[0,1]]"),
        ("０.61", "0.6065"),
        ("０.61", "e^-0.5"),
        ("No, it is not upper triangular", "Yes"),
        ("yes or no", "Yes"),
        ("It has no zero row", "No"),
        ("It is not inconsistent", "No solution"),
        ("no solution or infinitely many solutions", "No solution"),
        ("no solution, infinitely many solutions", "No solution"),
        ("unique solution, infinitely many solutions, no solution", "No solution"),
        ("Outlook > Wind", "Wind"),
        ("unift", "Unfit"),
        ("'a', 'b'", "a', 'b"),
        ("git add", "git add ."),
        ("2^64 + 1", "2^64"),
    ],
)
def test_wrong_problem_answers_are_rejected(answer, key):
    assert not grade_problem_answer(answer, key)


def test_no_solution_is_accepted_in_every_listed_wording():
    for answer in ("no solutions", "The system is inconsistent.", "There is no solution"):
        assert grade_problem_answer(answer, "No solution"), answer


@pytest.mark.parametrize(
    ("answer", "key", "correct"),
    [
        ("fit()", "fit", True),
        ("'rbf'", "rbf", True),
        ("KNeighborsRegressor", "KNeighborsRegressor", True),
        ("c", "C", False),
        ("kneighborsregressor", "KNeighborsRegressor", False),
        ("wrong = C", "C", False),
    ],
)
def test_code_blanks_keep_capital_letters(answer, key, correct):
    assert is_code_blank("Fill in the blank: svc = SVC(____=1000)", key)
    assert bool(grade_problem_answer(answer, key, case_sensitive=True)) is correct


def test_only_code_names_in_a_blank_are_case_sensitive():
    assert not is_code_blank("Is the matrix upper triangular?", "Yes")
    assert not is_code_blank("Fill in the blank: a singular matrix has ____", "No solution")


def test_a_card_may_store_other_accepted_answers():
    options = {"final_answer": "kill $(pidof nginx)", "accepted_answers": ["pkill nginx", "killall nginx"]}
    final_answer, _ = problem_payload(options, "")
    keys = [final_answer, *accepted_answers(options)]

    assert any(grade_problem_answer("pkill nginx", key) for key in keys)
    assert not any(grade_problem_answer("kill nginx", key) for key in keys)
    assert accepted_answers({"final_answer": "4"}) == []
    assert accepted_answers([]) == []


ROW_OPERATIONS = [
    "Interchange two rows",
    "Multiply a row by a nonzero constant",
    "Add a multiple of one row to another row",
]
ROW_QUESTION = "List the three types of elementary row operations in the order they are usually taught."
TREE_NODES = [
    "Root node – the topmost node representing the entire dataset.",
    "Decision (internal) node – a node that splits the data based on a feature.",
    "Leaf (terminal) node – a node with no children that provides the final prediction.",
]
ADABOOST_STEPS = [
    "Compute the weighted error of the learner",
    "Calculate the learner’s weight based on its error",
    "Update instance weights: increase for mis‑classified, decrease for correctly classified",
]
METRICS = ["Accuracy", "Precision", "Recall", "F1‑score"]


@pytest.mark.parametrize(
    ("answer", "items", "question"),
    [
        ("3x2, 3x4, 3x1", ["3×2", "3×4", "3×1"], ""),
        ("R2 -> R2 - 3R1, R1 -> (1/2)R1", ["R2 → R2 – 3R1", "R1 → (1/2)R1"], ""),
        ("R1 <-> R2, R1 -> R1 + R2", ["R1 ↔ R2", "R1 → R1 + R2"], ""),
        ("k != 0, k is a real number", ["k ≠ 0", "k is a real number"], ""),
        (
            "AB, AE, BC, BD, CA, DC, EF, FC, FD",
            ["A·B", "A·E", "B·C", "B·D", "C·A", "D·C", "E·F", "F·C", "F·D"],
            "",
        ),
        ("VMware Workstation, VirtualBox, Hyper-V", ["VMware Workstation", "VirtualBox", "Hyper‑V"], ""),
        (
            "owner, group, others",
            ["owner (user)", "group", "others"],
            "Name two Linux file permission categories that can be modified with the chmod command.",
        ),
        (
            "lists, dictionaries, if statements",
            ["Lists", "Dictionaries", "If statements", "For loops", "While loops"],
            "Identify three programming concepts reviewed in the Python Programming Review lab.",
        ),
        ("accuracy, precision", METRICS, "Name two evaluation metrics commonly used for a binary classifier."),
        ("learning rate, n estimators, max depth", ["learning_rate", "n_estimators", "max_depth"], ""),
        ("root node, decision node, leaf node", TREE_NODES, ""),
        ("5 7 9", ["5", "7", "9"], ""),
        (", ".join(ROW_OPERATIONS), ROW_OPERATIONS, ROW_QUESTION),
        ("Mean, median, and mode.", ["Mean", "Median", "Mode"], ""),
        ("C and gamma", ["C", "gamma"], ""),
        ("1. Mean\n2. Median\n3. Mode", ["Mean", "Median", "Mode"], ""),
        ("OR, AND, NOT", ["OR", "AND", "NOT"], ""),
        ("OR\nAND\nNOT", ["OR", "AND", "NOT"], ""),
        ("5 7 9.", ["5", "7", "9"], ""),
        ('"red, blue", green', ["red, blue", "green"], ""),
        ("gamma - kernel width, C - penalty", ["C", "gamma"], ""),
        ("easy to interpret and visualize, rank", ["Easy to interpret (and visualize)", "Rank"], ""),
        # An apostrophe inside a word does not open a quote.
        (
            "Compute the weighted error of the learner, Calculate the learner's weight based on its error, "
            "Update instance weights",
            ADABOOST_STEPS,
            "",
        ),
        ("don't overfit, the learners' votes", ["Don’t overfit", "The learners’ votes"], ""),
        # An item with its own commas can still be typed as it is stored.
        (", ".join(ADABOOST_STEPS), ADABOOST_STEPS, ""),
    ],
)
def test_right_enumeration_answers_are_accepted(answer, items, question):
    result = grade_enumeration_result(answer, items, question)

    assert result.correct
    assert result.unmatched_entries == []


@pytest.mark.parametrize(
    ("answer", "items", "question"),
    [
        ("-3, -5, 0", ["-3", "5", "0"], ""),
        ("-4, 0, 8", ["4", "0", "8"], ""),
        ("5 0 2 0 7 0 3 0 9", ["5", "7", "9"], ""),
        ("5 0 2, 7, 9", ["5", "7", "9"], ""),
        ("not mean, not median, not mode", ["Mean", "Median", "Mode"], ""),
        (
            "C, gamma, kernel, degree, coef0",
            ["C", "gamma"],
            "Name the two main parameters of an RBF-kernel SVM.",
        ),
        (", ".join(reversed(ROW_OPERATIONS)), ROW_OPERATIONS, ROW_QUESTION),
        ("Reflexive, Symetric, Transitive", ["Reflexive", "Symmetric", "Transitive"], ""),
        ("R2 -> R2 - 5R1", ["R2 → R2 – 3R1"], ""),
        ("R1 -> R1 + R2 + R3", ["R1 → R1 + R2"], ""),
        ("accuracy and loss, precision", METRICS, "Name two evaluation metrics."),
        ("3x2 + 9, 3x4, 3x1", ["3×2", "3×4", "3×1"], ""),
        ("AB + C", ["A·B"], ""),
        ("second, first", ["First", "Second"], "List in\nthe order shown."),
        ("accuracy, accuracy", METRICS, "Name two evaluation metrics."),
        ("accuracy", METRICS, "Name two evaluation metrics."),
        ("data, write, close", ["file.write(data)", "write", "close"], ""),
        (
            "prepare, vote",
            ["Prepare", "Vote", "Commit", "Acknowledge"],
            "List the steps of the two-phase commit protocol.",
        ),
        ("", ["Mean"], ""),
        ("", [], ""),
    ],
)
def test_wrong_enumeration_answers_are_rejected(answer, items, question):
    assert not grade_enumeration_result(answer, items, question).correct


def test_enumeration_result_lists_caught_missed_and_unmatched():
    result = grade_enumeration_result("mean, average", ["Mean", "Median"])

    assert result.caught == ["Mean"]
    assert result.missed == ["Median"]
    assert result.unmatched_entries == ["average"]


@pytest.mark.parametrize(("question", "needed"), [("Name two.", 2), ("Name six.", 3), ("Name them.", 3)])
def test_the_question_says_how_many_items_are_needed(question, needed):
    assert needed_item_count(["a", "b", "c"], question) == needed


@pytest.mark.parametrize(
    "question",
    [
        "List the steps of the two-phase commit protocol.",
        "Name the twenty-two amino acids.",
    ],
)
def test_hyphenated_number_words_do_not_shrink_needed_item_count(question):
    items = ["Prepare", "Vote", "Commit", "Acknowledge"]
    assert needed_item_count(items, question) == 4


@pytest.mark.parametrize(
    "answer",
    [
        "%" * 2000,
        "1/" * 999 + "1",
        "[" * 1000 + "]" * 1000,
        "0e999999999",
        "1e999999999",
        "sqrt(((sin(2)/9999999^99)-99))",
        "0e309",
        "0e309 + 2i",
        "1 + 0e 309i",
        "exp(exp(exp(exp(99))))",
        "e^0.0001*x + e^99.9999*x^99",
        "(x+y)^-99",
    ],
)
def test_oversized_answers_are_rejected_promptly(answer):
    started = perf_counter()
    assert not grade_problem_answer(answer, "4")
    assert not grade_problem_answer(answer, "x + e^0.0003")
    assert not grade_problem_answer(f"{answer}, 2", "(1,2)")
    assert perf_counter() - started < 3


def test_too_many_entries_are_rejected_promptly():
    products = ["A·B", "A·E", "B·C", "B·D", "C·A", "D·C", "E·F", "F·C", "F·D"]
    started = perf_counter()
    result = grade_enumeration_result("x," * 1000, products)
    assert perf_counter() - started < 0.1
    assert not result.correct
    assert result.missed == products
