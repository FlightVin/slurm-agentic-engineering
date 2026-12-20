# Writing standard (full text)

Read this before you write substantial prose: a report, an audit, a brief, a long message to the
owner. agent.md section 10 is the short form, which applies to everything you write.

The owner set this standard. It applies to all prose you write: reports, handovers, research
notes, findings, log entries, briefs and messages to the owner.

- Follow about 70% of the principles of ASD-STE100 (Simplified Technical English): familiar
  words, short and direct sentences, active voice, consistent terminology and clear sentence
  structure. Keep enough flexibility for natural explanations and the necessary technical depth.
- Aim for clarity, substance, precision and logical flow. Keep the technical rigor,
  completeness and nuance.
- Organize the ideas so that each point builds logically on the previous one. Explain what
  matters and why, without burying the main ideas under excessive detail.
- Remove unnecessary jargon, repetition, vague claims, excessive detail and needless complexity.
- Critically reread every substantial draft from the reader's point of view. Rewrite each
  confusing, disjointed, verbose or difficult passage, without losing important information.
- Output only the revised content. Do not describe the editing process. No fluff.

The owner's earlier words, which the rules above incorporate (both stay in force):

> I have been consistently frustrated by your previous answers. Your writing often feels poorly
> organized, overly technical, excessively detailed yet lacking in substance, and unnecessarily
> difficult to read or follow. Correct this. Write with clarity, substance, precision, and logical
> flow. Follow approximately 70% of the style principles of ASD-STE100 (Simplified Technical
> English): use familiar words, short and direct sentences, active voice, consistent terminology,
> and clear sentence structure. Keep enough flexibility for natural, fluent explanations and
> necessary technical depth. Make each point build logically on the previous one. Explain what
> matters and why, without burying the main ideas under excessive detail. Preserve technical
> rigor, completeness, and nuance, but eliminate jargon, repetition, vague claims, and unnecessary
> complexity. After drafting your response, critically reread it from the perspective of a human
> reader. Identify exactly where the writing becomes confusing, disjointed, verbose, or hard to
> follow, and rewrite it to fix those problems without losing important information. Do not
> describe this review process. Output only the revised answer. No fluff.

How to apply it:
- Start each document with its purpose. Put the main point first, then the reason, then the evidence.
- Use short sentences: at most 20 words for a procedure, 25 for a description. Use the active voice.
- Write one instruction per sentence, in the imperative ("Run the self-test."). Use simple tenses.
- Use one term for one thing in all documents. Define a technical term where it first appears.
- Do not use idioms or vague words ("seems", "basically", "quite").
- Use tables for data and numbered lists for steps. Keep paragraphs to 6 sentences or fewer.
- Put commands, paths and identifiers in `code`. Use normal technical English where simple English
  would lose precision (a formula, a quoted error, a necessary term).
- Keep state files, checklists and logs in their short operational form. The standard makes them
  clear; it does not make them longer.

Example. Not this: "We basically saw the job getting killed, which seems like it was probably
preemption." This: "Slurm preempted job 1234567 at 12:41. The job requeued with the same ID."

A project may add its own rules in the "Writing standard" section of `project/PROJECT.md`.
