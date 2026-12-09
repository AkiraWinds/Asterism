# Future plans

Future bugs and optimizations noticed while using Asterism. Not for immediate work: an item here is picked up only when someone decides to work on it.

Add new items at the bottom as `- [ ] <what's wrong / what to improve> (added YYYY-MM-DD)`, and tick the box (or delete the line) once it ships.

- [ ] **Quality scoring is unreliable.** The same article can get very different quality scores depending on which newsletter delivered it (e.g. 20 from one sender, 40 from another). Revisit how quality is judged. (added 2026-12-09)
- [ ] **Duplicate items in the Radar feed.** The same article arrives via different newsletters and shows up more than once. Where to dedupe (ideally before the LLM step, to save tokens) is still being discussed. (added 2026-12-09)
- [ ] **Optimize knowledge graph building.** Rework how the graph is built, drawing on what's being learned from the Knowledge Graph Christmas calendar. Includes: (added 2026-12-09)
  - Knowledge graph model design.
  - Entity resolution.
  - Three layers: a documentation layer, an annotation layer, and a concept layer.
