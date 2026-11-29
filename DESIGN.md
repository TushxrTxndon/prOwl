# prOwl workspaces

The run is the unit of navigation. The walkthrough opens a finished run on its outcome. The operator monitor keeps Stop, approval, and issue intake within reach. On the public walkthrough, the initial selection is a recorded pull request. A link to a specific run takes precedence.

Both pages load `prowl/static/workspace.css`. Neutral slate surfaces frame the evidence. Muted teal identifies selection and navigation. Mint, amber, and coral accompany text labels for completed, active, and stopped work. Status lights are static. The paired eyes identify prOwl in both headers. The timeline connects the triggering event to its recorded outcome.

On narrow screens, the walkthrough uses a native run picker and a six-stage grid. Keyboard focus must survive an idle refresh. Both pages share the visibility-aware polling and selection loader in `refresh.js`. The published walkthrough reads immutable recordings and has no live controls.

A recorded PR leads with the review verdict and its highest-severity grounded finding. The exact source quote, test comparison, patch coverage and GitHub delivery appear ahead of the run timeline. The finish state describes what the agent accomplished. The GitHub delivery state describes what the server accepted. For historical recordings, coverage and quote details reflect the evidence saved at the time.

The monitor opens on the selected run and its GitHub publication controls. The run sidebar offers an attention filter. Publication uses the server’s action receipt for success, partial failure, and uncertain delivery. Repository activity, issue intake, and the workflow map use native disclosures. The monitor and walkthrough share the existing CSS variables in `workspace.css`.

The run list filters by attention and searches by title, repository, or delivery. Completed runs default to the report. Active runs default to activity. A selected tab remains in the URL.

The published walkthrough puts trace verification alongside the run's evidence. Verify, edit, and truncate operate on separate browser copies of the same JSONL. The result uses text and the shared status colors. A hash-pinned link carries the reference into a new session. The README uses the stop drill receipt for its brief animation and supplies a still image for reduced motion.
