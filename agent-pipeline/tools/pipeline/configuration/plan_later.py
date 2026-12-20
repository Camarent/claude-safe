"""Plan-size settings: how many files a task may list (plan_rules_gates.predicted_weight)."""

PIN_TESTS_NOT_SIZED = True  # a test file that plan_pins requires for a data or setting file a task edits is not counted toward TASK_FILES_FAIL

# fnmatch globs of generated-list paths (API exports, knip baseline, pinned lists): a gate rewrites them, so a Done that names one needs it in Predicted paths (plan_done_generated.check)
GENERATED_LIST_GLOBS = ("*api-exports*", "*knip*baseline*.json", "*pinned*.txt")
