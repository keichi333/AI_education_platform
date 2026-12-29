ALTER TABLE quiz_interactions ADD COLUMN rubric_criteria_json TEXT NOT NULL DEFAULT '[]';
ALTER TABLE quiz_interactions ADD COLUMN criteria_results_json TEXT NOT NULL DEFAULT '[]';
