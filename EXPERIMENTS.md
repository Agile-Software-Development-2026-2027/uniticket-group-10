# The `experiments` branch

This branch changes how the assistant finds the right form. Everything happens inside
`find_ticket_categories` (search, then the decision model Jev, then the decision rule): the graph, the
triage agent, the form filler and the widget are the same as on `main`.

It is meant to be tried, then ported to `main` in small pull requests. Do not open a pull request from
it as it is.

## Results on the benchmark

1128 simulated conversations (564 cases, run twice):

- All the pieces together: **1066** right answers against **1001** for `main` as it was on 30/11.
  Wrong forms go from **74 to 21**.
- With the twin question too: **1070**, the best result measured.
- Each piece alone moves only a few cases: the gain is clear only with all of them together.
- What the benchmark measures: whether the assistant reaches the right form. The simulated user opens
  the right card whenever it is shown and writes at most 4 messages. Differences below about 20 out of
  1128 are within the noise between runs.

## What it changes

1. **Department confirmation.** Before proposing a single form of a department the user has not
   named, the assistant asks whether that is the department they need. If the user says no, the form
   is left out of the next search. This is the piece that matters most: without it, wrong forms go
   from about 16 to 50.
2. **Stop asking.** After one question, if "no form fits" is still the most likely answer, the
   assistant says there is no form instead of asking again.
3. **Rich cards.** Jev also reads who each form is for, a cleaned-up description and the fields that
   set it apart from the other forms (Django side and agent side).
4. **Department full name.** The assistant gets the full name of a form's department, so it no longer
   guesses what an acronym stands for.
5. **Twin question.** If a nearly identical form is still possible ("Chiusura Erasmus Studio" or
   "... Traineeship"), the assistant asks which one the user needs.
6. **`conversation.py`.** Functions that read back the conversation: questions already asked,
   department confirmations asked and refused. A refactor, with no change in behaviour.
7. **Cleanup.** Two tools nobody called are removed, and the default model is the same as in
   `docker-compose.yml`.

The `set_field` fixes this branch used to carry are already on `main` (#52).

## Dropped

- A general question to choose between several forms (which department, or what differs between
  them): no gain on the benchmark (1035 against 1049: worse in 37 cases, better in 23, not
  significant). Most of the lost cases are conversations that ended without a form, and the benchmark
  does not reward questions much, since its user opens the right card as soon as it is shown. Only the
  twin question was kept.
- Asking before searching a bare topic, HyDE, and showing the decision model more titles: no
  measurable gain.

## Try it

Start the stack on this branch as described in the README (`docker compose up --build`). Two
requests that should show the new behaviour:

- ask for something only a department's form covers, without naming your department or degree
  course: the assistant should ask which department you need;
- "devo chiudere l'erasmus": it should ask whether you need Erasmus Studio or Traineeship.

## Porting to `main`

About 8 small pull requests (under 200 lines each), in this order: cleanup; department confirmation
(2 pull requests, with `conversation.py`); stop asking; rich cards on the Django side; rich cards on
the agent side with the department full name; twin question (2 pull requests).
