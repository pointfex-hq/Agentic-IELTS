import { wordLimitInstruction, type QuestionGroup } from "../types";

/** The group instructions, plus the word limit when the instructions do not already state it in any letter case. */
export function GroupInstructions({ group }: { group: QuestionGroup }) {
  const limit = wordLimitInstruction(group.word_limit);
  return <>
    <p className="text-ink">{group.instructions}</p>
    {limit && !group.instructions.toUpperCase().includes(limit) && <p className="font-semibold text-ink">{limit}</p>}
  </>;
}
