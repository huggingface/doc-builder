const closestFormula = (node: Node) =>
	(node instanceof Element ? node : node.parentElement)?.closest(".katex");

/**
 * `copy` event handler for pages with math.
 *
 * KaTeX renders every formula twice (MathML for screen readers, HTML for display) and builds the
 * visible one out of stacked boxes, so a native copy pastes each symbol twice, on separate lines.
 * When the selection contains math, this puts each formula's TeX source, without `$` delimiters,
 * on the clipboard instead. Any other copy is left to the browser.
 */
export function copyKatexAsTex(event: ClipboardEvent): void {
	const selection = window.getSelection();
	if (event.defaultPrevented || !event.clipboardData || !selection || selection.isCollapsed) {
		return;
	}
	// Firefox can select several ranges (table cells, for one); copying only the first loses text
	if (selection.rangeCount > 1) return;

	// a selection that starts or ends inside a formula takes the whole formula
	const range = selection.getRangeAt(0).cloneRange();
	const startFormula = closestFormula(range.startContainer);
	const endFormula = closestFormula(range.endContainer);
	if (startFormula) range.setStartBefore(startFormula);
	if (endFormula) range.setEndAfter(endFormula);

	// `cloneContents` leaves out the table or list around selected rows or items, and a paste target
	// would drop rows that have no table, so put those wrappers back
	let content: Node = range.cloneContents();
	let ancestor: Node | null = range.commonAncestorContainer;
	const wrappers = "table, thead, tbody, tfoot, tr, ul, ol";
	while (ancestor instanceof Element && ancestor.matches(wrappers)) {
		const wrapper = ancestor.cloneNode(false);
		wrapper.appendChild(content);
		content = wrapper;
		ancestor = ancestor.parentNode;
	}

	const container = document.createElement("div");
	container.appendChild(content);
	const formulas = container.querySelectorAll(".katex");
	if (!formulas.length) return;

	for (const formula of formulas) {
		const tex = formula.querySelector('annotation[encoding="application/x-tex"]')?.textContent;
		if (tex) formula.replaceWith(tex.trim());
	}
	// display math is on its own line only through KaTeX's CSS, which a paste target doesn't have
	for (const display of container.querySelectorAll(".katex-display")) {
		const block = document.createElement("div");
		block.append(...display.childNodes);
		display.replaceWith(block);
	}

	// like a native copy, keep links and images working wherever they are pasted
	for (const element of container.querySelectorAll("a[href], img[src]")) {
		// the properties read as absolute URLs, the attributes may be relative
		if (element instanceof HTMLAnchorElement) element.setAttribute("href", element.href);
		if (element instanceof HTMLImageElement) element.setAttribute("src", element.src);
	}
	const html = container.innerHTML;

	// `innerText` keeps paragraph and line breaks, but only for elements that are rendered, so the
	// copy goes into the page off screen. Embeds would load again there and a checked radio button
	// would uncheck the original; none of them contribute text.
	container.querySelectorAll("iframe, video, audio, input").forEach((element) => element.remove());
	container.style.cssText = "position: fixed; left: -9999px; top: 0; width: 800px";
	document.body.appendChild(container);
	const text = container.innerText;
	container.remove();

	event.clipboardData.setData("text/plain", text);
	event.clipboardData.setData("text/html", html);
	event.preventDefault();
}
