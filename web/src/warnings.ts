/** Keep the disclosure open as more results arrive for the same run. */
export class WarningList {
  readonly element = document.createElement("details");
  private summary = document.createElement("summary");
  private list = document.createElement("ul");

  constructor(private context = "simulation") {
    this.element.className = "warnings";
    this.element.hidden = true;
    this.summary.setAttribute("aria-live", "polite");
    this.element.append(this.summary, this.list);
  }

  update(messages: (string | null | undefined)[]) {
    const unique = new Set(messages.filter((message): message is string => !!message));
    this.element.hidden = !unique.size;
    if (!unique.size) this.element.open = false;
    this.summary.textContent = `${unique.size} ${this.context} warning${unique.size === 1 ? "" : "s"}`;
    this.list.replaceChildren();
    for (const message of unique) {
      const item = document.createElement("li");
      item.textContent = message;
      this.list.append(item);
    }
  }
}
