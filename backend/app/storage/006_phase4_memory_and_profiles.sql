CREATE TABLE IF NOT EXISTS learner_profiles (
    profile_id TEXT PRIMARY KEY DEFAULT 'default',
    declared_level TEXT NOT NULL DEFAULT 'beginner',
    effective_level TEXT NOT NULL DEFAULT 'beginner',
    ability_theta REAL NOT NULL DEFAULT -0.6,
    profile_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL
);
