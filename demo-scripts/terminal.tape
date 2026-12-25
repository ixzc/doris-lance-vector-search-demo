# Doris 4.2 + Lance vector search — terminal demo recording.
# Requires: demo stack running, mysql client on PATH,
#           demo-scripts/prepare_terminal_demo.sh already run.
# Run: vhs demo-scripts/terminal.tape
# Non-default FE query port: sed -i '' 's/PORT=9030/PORT=9130/' demo-scripts/terminal.tape

Output assets/terminal-demo.mp4
Output assets/terminal-demo.gif

Set Shell "bash"
Set FontSize 16
Set Width 1440
Set Height 810
Set Theme "Catppuccin Latte"
Set Padding 24
Set TypingSpeed 55ms

Hide
Type "PORT=9030" Enter
Type "clear" Enter
Show

Type "# Apache Doris 4.2 × Lance — distributed vector search in plain SQL"
Sleep 1500ms
Enter
Enter

Type "# 1) Register the Lance warehouse. No import, no ETL — query in place."
Sleep 1200ms
Enter
Type "mysql -h127.0.0.1 -P$PORT -uroot -t < /tmp/lance-demo/01_catalog.sql"
Sleep 700ms
Enter
Sleep 6s
Enter

Type "# 2) Semantic Top-10 over 20,000 MiniLM embeddings: 'space exploration'."
Sleep 1200ms
Enter
Type "mysql -h127.0.0.1 -P$PORT -uroot -t < /tmp/lance-demo/q1_semantic.sql"
Sleep 700ms
Enter
Sleep 7s
Enter

Type "# 3) Same search, prefiltered to Sci/Tech BEFORE picking candidates."
Sleep 1200ms
Enter
Type "mysql -h127.0.0.1 -P$PORT -uroot -t < /tmp/lance-demo/q2_prefilter.sql"
Sleep 700ms
Enter
Sleep 7s
Enter

Type "# 4) EXPLAIN: the ANN index is right there in the plan."
Sleep 1200ms
Enter
Type "mysql -h127.0.0.1 -P$PORT -uroot < /tmp/lance-demo/q3_explain.sql | grep -iE 'lanceVector|lanceMetric' | head -4"
Sleep 700ms
Enter
Sleep 6s
Enter

Type "# 5) Retrieval + analytics in ONE statement: Top-50 'market' hits by desk."
Sleep 1200ms
Enter
Type "mysql -h127.0.0.1 -P$PORT -uroot -t < /tmp/lance-demo/q4_join.sql"
Sleep 700ms
Enter
Sleep 8s
Enter

Type "# 6) BM25 full-text search on the same Lance dataset."
Sleep 1200ms
Enter
Type "mysql -h127.0.0.1 -P$PORT -uroot -t < /tmp/lance-demo/q5_fts.sql"
Sleep 700ms
Enter
Sleep 6s
Enter

Type "# One engine. Vector search, full-text search, and OLAP — in SQL."
Sleep 2500ms
Enter

Hide
Type "clear" Enter
Show
Sleep 1s
