"""Small, locally runnable project exercises for the public skill vocabulary."""

# Each card has a starting task and one extension for each longer timebox.
CARDS = {
    ("swe", "rest_api"): (
        "Build a saved-list endpoint",
        "Design and test the HTTP contract for saving an item to an in-memory list.",
        "Implement POST /saved for a JSON body with one required item ID.",
        "Add GET /saved and define what happens when the same item is saved twice.",
        "Add automated tests for malformed JSON and duplicate requests.",
        "A runnable endpoint, a sample request and response, and a test transcript.",
        "A valid create returns 201 and a request with a missing ID returns 400.",
        "Which HTTP methods are idempotent, and how does that affect retries?",
    ),
    ("swe", "testing"): (
        "Write regression tests for a parser",
        "Pin down the behavior of a small parser before changing its implementation.",
        "Write tests for parsing a comma-separated list with whitespace and empty input.",
        "Reproduce a trimming bug with a failing test and fix the parser.",
        "Refactor the parser and use a parameterized test to cover malformed input.",
        "A parser, a test file, and the command that runs the suite.",
        "Changing the parser to keep surrounding spaces causes at least one test to fail.",
        "How does a regression test differ from a test that mirrors the implementation?",
    ),
    ("swe", "docker"): (
        "Package a tiny command-line app",
        "Make a local script runnable from a reproducible container build.",
        "Write a Dockerfile that copies a script into a pinned base image and runs it.",
        "Add a .dockerignore and run the process as a non-root user.",
        "Reorder build steps to cache dependency installation and compare rebuild behavior.",
        "A Dockerfile, a build/run recipe, and sample output.",
        "A clean build runs the command and produces the expected output.",
        "Which input changes invalidate a cached image layer?",
    ),
    ("data", "sql"): (
        "Audit a signup funnel",
        "Compute signup-to-activation rates without duplicating users.",
        "In SQLite, load synthetic signups and activations, then count activations by cohort.",
        "Include a cohort with no activations and a user who activated more than once.",
        "Add a date window and verify the results against hand-counted fixtures.",
        "A SQL script, seed rows, and a cohort summary table.",
        "Repeated activation rows leave the unique-user count unchanged.",
        "How can a filter on a LEFT JOIN accidentally drop unmatched rows?",
    ),
    ("data", "python"): (
        "Validate and summarize a CSV",
        "Make a small data pipeline report both accepted rows and rejected inputs.",
        "Write a script that reads synthetic transaction rows and sums amounts by category.",
        "Detect missing categories and invalid amounts, and report rejected line numbers.",
        "Add a second input and check that column order does not change the result.",
        "A Python script, sample CSVs, and a reproducible summary.",
        "Valid totals and rejected-row counts match the hand-checked fixture.",
        "When should a pipeline reject an input file instead of skipping a row?",
    ),
    ("data", "excel"): (
        "Reconcile two inventory sheets",
        "Build a workbook that makes missing and inconsistent values visible.",
        "Create two synthetic inventory sheets and use a lookup to match item IDs.",
        "Flag missing and duplicate IDs and compare quantities for matched rows.",
        "Build a pivot summary by category and reconcile it to the raw totals.",
        "A workbook with formulas and a hand-checked reconciliation.",
        "A missing item is flagged and never treated as zero stock.",
        "How do absolute and relative references change when a formula is copied?",
    ),
    ("ai_ml", "pytorch"): (
        "Train a tiny PyTorch classifier",
        "Inspect an end-to-end training loop on reproducible synthetic data.",
        "Create a seeded two-class tensor dataset and train a linear model over mini-batches.",
        "Add a held-out split and compute evaluation loss under no_grad.",
        "Check how learning rate changes loss on the same seeded split.",
        "A training script or notebook with a loss trace and held-out metrics.",
        "A rerun with the same seed and split reproduces the baseline within a stated tolerance.",
        "Why do training loops clear the gradients before the next backward pass?",
    ),
    ("ai_ml", "scikit_learn"): (
        "Compare a classifier with a baseline",
        "Use a leakage-resistant pipeline to test whether a model beats a simple baseline.",
        "Generate a labeled dataset and compare a dummy classifier with logistic regression.",
        "Use a Pipeline for scaling and compare stratified cross-validation scores.",
        "Introduce class imbalance and explain how accuracy and balanced accuracy change.",
        "A reproducible script, split definition, and baseline comparison table.",
        "The scaler fits only on training rows for each fold.",
        "Why can fitting a scaler before splitting make validation overly optimistic?",
    ),
    ("ai_ml", "huggingface"): (
        "Inspect tokenization on synthetic text",
        "Trace how a Hugging Face tokenizer turns text into model inputs.",
        "Build a tiny local vocabulary with the Tokenizers library and encode three sentences.",
        "Batch inputs of different lengths and inspect padding and attention masks.",
        "Compare the behavior of unknown tokens and truncation across a fixed test set.",
        "A script and a table showing input text, tokens, IDs, and masks.",
        "Pad positions are masked and a long input stays within the configured token limit.",
        "What gets lost when text is truncated before a model sees it?",
    ),
}


def exercise(family, skill, minutes, examples):
    key = family, skill
    curated = key in CARDS
    label = skill.replace("_", " ")
    if curated:
        title, objective, start, extend, validate, deliverable, check, question = CARDS[key]
    else:
        title = f"Practice {label} with a minimal example"
        objective = f"Demonstrate one {label} task applicable to {family} work."
        start = "Choose one operation, write down the expected output, and implement it on a synthetic input."
        extend = "Make a second input that exercises one boundary case and explain the result."
        validate = "Test an invalid input, document how it is handled, and capture the output."
        deliverable = "A minimal runnable artifact, sample input, and a short run recipe."
        check = "The run recipe reproduces the expected output on the sample input."
        question = f"What assumption does your {label} example depend on, and how would you test it?"
    steps = [start]
    if minutes >= 60:
        steps.append(extend)
    if minutes == 120:
        steps.append(validate)
    steps.append("Run the example from scratch and record one thing you would change next.")
    return {
        "family": family, "skill": skill, "curated": curated, "title": title,
        "objective": objective, "steps": steps, "deliverable": deliverable,
        "acceptance": [check], "recall": [question], "examples": examples,
    }
