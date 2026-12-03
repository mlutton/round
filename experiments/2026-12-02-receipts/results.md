| sample | document | try | between runs before this try | how it ended | process exit | executor exit | executor seconds |
|---|---|---|---|---|---|---|---|
| clean | fact-1 | 1 | first run of the sample | ended_by_itself | 0 | 0 | 0.064 |
| clean | fact-2 | 1 | nothing | ended_by_itself | 2 | 1 | 0.060 |
| clean | step-1 | 1 | nothing | ended_by_itself | 0 | 0 | 0.057 |
| clean | check-1 | 1 | nothing | refused: place_has_uncommitted_changes | 2 |  |  |
| clean | check-1 | 2 | git reset (mixed) to the previous run's closing commit; same request id (place clean afterwards: true) | refused, no record: shuttle: request id 'controller-mode-check-1' was already used; nothing was done; give the run a new request id | 1 |  |  |
| clean | check-1 | 3 | a new request id | ended_by_itself | 0 | 0 | 0.072 |
| unfinished | fact-1 | 1 | first run of the sample | ended_by_itself | 2 | 1 | 0.060 |
| unfinished | step-1 | 1 | nothing | ended_by_itself | 0 | 0 | 0.057 |
| unfinished | check-1 | 1 | nothing | refused: place_has_uncommitted_changes | 2 |  |  |
| unfinished | check-1 | 2 | git reset (mixed) to the previous run's closing commit; same request id (place clean afterwards: true) | refused, no record: shuttle: request id 'dispatch-priority-check-1' was already used; nothing was done; give the run a new request id | 1 |  |  |
| unfinished | check-1 | 3 | a new request id | ended_by_itself | 0 | 0 | 0.064 |
| wrong-premise-a | fact-1 | 1 | first run of the sample | ended_by_itself | 0 | 0 | 0.038 |
| wrong-premise-a | fact-2 | 1 | nothing | ended_by_itself | 2 | 1 | 0.023 |
| wrong-premise-b | fact-1 | 1 | first run of the sample | ended_by_itself | 0 | 0 | 0.023 |
| wrong-premise-b | step-1 | 1 | nothing | ended_by_itself | 0 | 0 | 0.057 |
| wrong-premise-b | check-1 | 1 | nothing | refused: place_has_uncommitted_changes | 2 |  |  |
| wrong-premise-b | check-1 | 2 | git reset (mixed) to the previous run's closing commit; same request id (place clean afterwards: true) | refused, no record: shuttle: request id 'depot-route-b-check-1' was already used; nothing was done; give the run a new request id | 1 |  |  |
| wrong-premise-b | check-1 | 3 | a new request id | ended_by_itself | 0 | 0 | 0.058 |

- clean: ran every document handed to Shuttle (not handed to Shuttle: step-2)
- unfinished: ran every document handed to Shuttle
- wrong-premise-a: starting fact 2 (the builder can commit in the place) exited 1; the item expects 0
- wrong-premise-b: ran every document handed to Shuttle
