/** Actions that the command palette asks a page to do. */
export const EVALUATE_SAMPLE = "hitnquit:evaluate-sample";
export const COMPARE_ALL = "hitnquit:compare-all";

export const ask = (name: string, detail?: string) => window.dispatchEvent(new CustomEvent(name, { detail }));
