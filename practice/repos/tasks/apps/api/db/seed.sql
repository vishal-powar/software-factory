INSERT INTO tasks (title, done, created_at) VALUES
  ('Buy milk', FALSE, NOW() - INTERVAL '2 days'),
  ('Book dentist', TRUE, NOW() - INTERVAL '1 day'),
  ('Write report', FALSE, NOW());
