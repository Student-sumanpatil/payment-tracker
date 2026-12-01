// Says how a category was chosen, so the user knows how much to trust it.
export function methodNote(method, confidence) {
  switch (method) {
    case "USER":
      return "your own choice";
    case "RULE":
      return "matched a keyword";
    case "MODEL":
      return confidence == null
        ? "predicted by the model"
        // rounded down, so the screen never claims 100% certainty it does not have
        : `predicted by the model, ${Math.min(99, Math.floor(confidence * 100))}% sure`;
    case "LLM":
      return "suggested by AI";
    default:
      return "no automatic match";
  }
}

/** The line under the category list on the payment confirmation. */
export function quoteHint(method, confidence) {
  const note = methodNote(method, confidence);
  return `${note[0].toUpperCase()}${note.slice(1)}. Change it if it is wrong.`;
}
