import type { ChoiceRendererProps } from "./types";

export function slotChoice(props: ChoiceRendererProps, questionId: string) {
  return (questionId === props.question.id ? props.value : props.answers[questionId])?.choice;
}

export function selectionLimit(props: ChoiceRendererProps) {
  return Math.min(props.group.n_correct ?? 0, props.group.questions.length);
}

export function selectedChoices(props: ChoiceRendererProps) {
  const options = new Set(props.group.options?.map(({ key }) => key));
  const keys = props.group.questions.flatMap(({ id }) => {
    const choice = slotChoice(props, id);
    return choice !== undefined && options.has(choice) ? [choice] : [];
  });
  return new Set(keys);
}

export function selectChoice(props: ChoiceRendererProps, questionId: string, key: string) {
  if (!props.disabled && props.group.options?.some((option) => option.key === key)) {
    props.onChange({ choice: key }, questionId);
  }
}

export function toggleChoice(props: ChoiceRendererProps, key: string, checked: boolean) {
  if (props.disabled || !props.group.options?.some((option) => option.key === key)) return;

  const selected = selectedChoices(props);
  if (selected.has(key) === checked) return;
  if (checked) {
    if (selected.size >= selectionLimit(props)) return;
    selected.add(key);
  } else {
    selected.delete(key);
  }

  const slots = [...props.group.questions].sort(
    (left, right) => (left.number ?? Infinity) - (right.number ?? Infinity),
  );
  const sortedKeys = [...selected].sort();
  slots.forEach(({ id }, index) => {
    const choice = sortedKeys[index];
    if (choice !== slotChoice(props, id)) {
      props.onChange(choice === undefined ? undefined : { choice }, id);
    }
  });
}
