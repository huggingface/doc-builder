import hljs from "highlight.js";
import { mdsvex } from "mdsvex";
import katex from "katex";
import { visit } from "unist-util-visit";
import htmlTags from "html-tags";
import { readdir } from "fs/promises";
import path from "path";
import * as cheerio from "cheerio";
import { renderSvelteChars } from "../utils.js";

// Wrap >>> and ... at the start of lines in hljs-meta spans so the CSS
// `select-none` rule makes them unselectable when copying code.
// highlight.js only does this natively for python-repl/pycon; for bash and
// other languages the prompt appears as plain &gt;&gt;&gt; in the HTML.
hljs.addPlugin({
	"after:highlight": (result) => {
		result.value = result.value
			.replace(/^(&gt;&gt;&gt;[ \t])/gm, '<span class="hljs-meta">$1</span>')
			.replace(/^(\.\.\.[ \t])/gm, '<span class="hljs-meta">$1</span>');
	},
});

/**
 * inside `<code>` html elements, we need to replace `&amp;` with `&`
 * to correctly render escaped characters like `<`, `{`, etc.
 * used for Doc
 * @param {string} code
 */
function renderCode(code) {
	const REGEX_CODE_TAG = /<code>(((?!<code>).)*)<\/code>/gms;
	return code.replace(
		REGEX_CODE_TAG,
		(_, group1) => `<code>${group1.replace(/&amp;/gm, "&")}</code>`
	);
}

/**
 * Svelte 5 raises a compile error (`node_invalid_placement`) when `<tr>` is a
 * direct child of `<table>`, because browsers auto-insert `<tbody>` during
 * parsing, which would break hydration. Raw-HTML tables in doc markdown
 * commonly omit `<tbody>` (e.g. `<table><tr>...`), so add it explicitly —
 * the resulting DOM is identical to what browsers produced for the old output.
 * @param {string} code
 */
function wrapTableRowsInTbody(code) {
	return code
		.replace(/(<table\b[^>]*>)(\s*)(<tr\b)/g, "$1$2<tbody>$3")
		.replace(/(<\/tr>)(\s*)(<\/table>)/g, "$1</tbody>$2$3");
}

function addFullWidthClassToTables(code) {
	return code.replace(/<table\b([^>]*)>/g, (match, attrs) => {
		if (attrs.includes('class="')) {
			// Add to existing class
			return match.replace(/class="([^"]*)"/, 'class="$1 full-width"');
		} else if (attrs.includes("class='")) {
			// Add to existing class (single quotes)
			return match.replace(/class='([^']*)'/, "class='$1 full-width'");
		} else {
			// Add new class attribute
			return `<table${attrs} class="full-width">`;
		}
	});
}

const WRAP_CODE_BLOCKS_FLAG = "<!-- WRAP CODE BLOCKS -->";
const STRETCH_TABLES_FLAG = "<!-- STRETCH TABLES -->";
// Pages are preprocessed concurrently, so a page's flags can't live in module-level variables:
// they would be overwritten by whichever page started preprocessing last. The code highlighter
// only knows the filename of the page, so the pages that wrap their code blocks go by filename.
const filesWrappingCodeBlocks = new Set();

export const mdsvexPreprocess = {
	markup: async ({ content, filename }) => {
		if (filename.endsWith("+page.svelte")) {
			const markedKatex = {};
			// if (filename.includes("course/")) {
			// 	content = addCourseImports(content);
			// }
			const isFragment = content.startsWith(DOCSTRING_FRAGMENT_MARKER);
			const wrapCodeBlocks = content.includes(WRAP_CODE_BLOCKS_FLAG);
			const stretchTables = content.includes(STRETCH_TABLES_FLAG);
			content = markKatex(content, markedKatex);
			content = escapeSvelteConditionals(content);
			if (wrapCodeBlocks) {
				filesWrappingCodeBlocks.add(filename);
			}
			let processed;
			try {
				processed = await _mdsvexPreprocess.markup({ content, filename });
			} finally {
				if (wrapCodeBlocks) {
					filesWrappingCodeBlocks.delete(filename);
				}
			}
			processed.code = renderKatex(processed.code, markedKatex, isFragment);
			processed.code = renderCode(processed.code, filename);
			processed.code = wrapTableRowsInTbody(processed.code);
			if (stretchTables) {
				processed.code = addFullWidthClassToTables(processed.code);
			}
			return processed;
		}
		return { code: content };
	},
};

/**
 * Latex support in mdsvex
 * @param {string} content
 * @param {Record<any, any>} markedKatex
 */
function markKatex(content, markedKatex) {
	const REGEX_LATEX_DISPLAY = /\n\$\$([\s\S]+?)\$\$/g;
	const REGEX_LATEX_INLINE = /(\s)\\\\\(([\s\S]+?)\\\\\)/g;
	// Match $...$ with whitespace boundaries to avoid matching in HTML/code
	const REGEX_LATEX_INLINE_DOLLAR = /(\s)(\$)([^$\n`<>]+?)(\$)(\s)/g;
	let counter = 0;
	return content
		.replace(REGEX_LATEX_DISPLAY, (_, tex) => {
			const displayMode = true;
			const marker = `KATEXPARSE${counter++}MARKER`;
			markedKatex[marker] = { tex, displayMode };
			return marker;
		})
		.replace(REGEX_LATEX_INLINE, (_, spaceBefore, tex) => {
			const displayMode = false;
			const marker = `KATEXPARSE${counter++}MARKER`;
			markedKatex[marker] = { tex, displayMode };
			// keep the whitespace before the math, like the `$...$` replacement below
			return spaceBefore + marker;
		})
		.replace(
			REGEX_LATEX_INLINE_DOLLAR,
			(match, spaceBefore, _openDollar, tex, _closeDollar, spaceAfter) => {
				const displayMode = false;
				const marker = `KATEXPARSE${counter++}MARKER`;
				markedKatex[marker] = { tex, displayMode };
				return spaceBefore + marker + spaceAfter;
			}
		);
}

/**
 * @param {string} code
 * @param {Record<any, any>} markedKatex
 * @param {boolean} isFragment whether `code` is a docstring fragment (see DOCSTRING_FRAGMENT_MARKER)
 */
function renderKatex(code, markedKatex, isFragment) {
	return code.replace(/KATEXPARSE[0-9]+MARKER/g, (marker) => {
		let { tex, displayMode } = markedKatex[marker];
		tex = tex.replaceAll("&#123;", "{");
		tex = tex.replaceAll("&#60;", "<");
		// docstring.js escapes the `}}` of docstring fragments, e.g. in `\frac{1}{\sqrt{x}}`
		tex = tex.replaceAll("}&zwnj;}", "}}");
		const html = katex.renderToString(renderSvelteChars(tex), {
			displayMode,
			throwOnError: false,
		});
		if (html.includes(`katex-error`)) {
			throw new Error(`[KaTeX] Error while parsing markdown\n ${html}`);
		}
		// A docstring fragment is HTML, which the Docstring component renders with `{@html}`: a
		// nested `{@html}` tag would be shown as text. In the Svelte markup of a page, the braces of
		// the KaTeX HTML (e.g. of `\frac{1}{2}` in its annotation) would be expressions.
		return isFragment ? html : `{@html ${JSON.stringify(html)}}`;
	});
}

async function findSvelteComponentNames(startDir) {
	let svelteFiles = [];

	async function searchDir(directory) {
		const files = await readdir(directory, { withFileTypes: true });

		for (const file of files) {
			const filePath = path.join(directory, file.name);
			if (file.isDirectory()) {
				await searchDir(filePath);
			} else if (path.extname(file.name) === ".svelte") {
				svelteFiles.push(path.basename(file.name, ".svelte")); // strip the directory and .svelte extension
			}
		}
	}

	await searchDir(startDir);
	return svelteFiles;
}

const dirPath = "./src/lib";
const svelteTags = await findSvelteComponentNames(dirPath);
const validTags = [...htmlTags, ...svelteTags];
let hfDocBodyStart = false;
let hfDocBodyEnd = false;

/**
 * Starts the markdown of a docstring fragment (a parameter description, a return type, etc., see
 * docstring.js), which is doc body as a whole: pages delimit theirs with the HF_DOC_BODY markers.
 */
export const DOCSTRING_FRAGMENT_MARKER = "<!--HF DOCSTRING FRAGMENT-->";

function addToTree(tree, node) {
	if (tree.length === 0 || tree[tree.length - 1].depth >= node.depth) {
		tree.push(node);
	} else {
		const sections = tree[tree.length - 1].sections || [];
		tree[tree.length - 1].sections = addToTree(sections, node);
	}
	return tree;
}

function getTitleText(node) {
	if (!node.children || node.children.length === 0) {
		return node.value ? node.value.trim() : "";
	}

	return node.children
		.map((child) => getTitleText(child))
		.join(" ")
		.trim();
}

function treeVisitor() {
	// Doc-body marker offsets, recomputed per document in transform(). Used to
	// decide whether a link/image node sits inside the doc body without
	// depending on visitor traversal order (see onLink).
	let bodyStartOffset = -1;
	let bodyEndOffset = Infinity;
	// Whether the document is a docstring fragment (see DOCSTRING_FRAGMENT_MARKER)
	let isFragment = false;
	// The markdown being transformed, which node positions index into
	let markdown = "";

	return transform;

	function transform(tree, file) {
		markdown = String(file);
		isFragment =
			tree.children[0]?.type === "html" && tree.children[0].value === DOCSTRING_FRAGMENT_MARKER;
		if (isFragment) {
			tree.children.shift();
		}
		let headings = [];
		visit(tree, "heading", (node, index, parent) => {
			const depth = node.depth;
			let title = getTitleText(node);
			let local = "";
			const match = title.match(/\[\s(.*?)\s\]$/);
			if (match && match[1]) {
				local = match[1];
				title = title.replace(match[0], "").trim();
			} else {
				local = title
					.trim()
					.toLowerCase()
					.replace(/\s+/g, "-") // Replace spaces with hyphens
					.replace(/[^\p{L}\p{N}-]+/gu, ""); // Keep letters, numbers, and hyphens only
			}
			headings = addToTree(headings, { title, local, sections: [], depth });

			// Create a svelte node (in remark grammar, the type is "html")
			const svelteNode = {
				type: "html",
				value: `<Heading title="${title.replaceAll(
					"{",
					"&#123;"
				)}" local="${local}" headingTag="h${depth}"/>`,
			};
			// Replace the old node with the new Svelte node
			parent.children[index] = svelteNode;
		});
		// The doc-body region is delimited by the HF DOC BODY markers. The
		// stateful isWithinDocBody() check only works for visitors running in
		// document order before the END marker is seen; for link/image URLs we
		// instead locate the marker offsets up front and compare positions.
		bodyStartOffset = -1;
		bodyEndOffset = Infinity;
		visit(tree, ["text", "html"], (node) => {
			if (["<!--HF DOCBUILD BODY START-->", "HF_DOC_BODY_START"].includes(node.value)) {
				bodyStartOffset = node.position?.start?.offset ?? -1;
			}
			if (["<!--HF DOCBUILD BODY END-->", "HF_DOC_BODY_END"].includes(node.value)) {
				bodyEndOffset = Math.min(bodyEndOffset, node.position?.start?.offset ?? Infinity);
			}
		});

		visit(tree, "text", onText);
		visit(tree, "html", onHtml);
		visit(tree, "link", onLink);
		visit(tree, "image", onLink);
		visit(tree, "blockquote", onBlockquote);

		// the page-level metadata would be a stray inline script inside a fragment
		if (isFragment) {
			return;
		}
		let jsonString = JSON.stringify(headings[0]);
		if (jsonString) {
			// huggingface.co reads two backslashes in the metadata as one: a backslash in a title is
			// spelled "\". Then the string literal below escapes its own backslashes, so that
			// `metadata` is this JSON exactly (a title's `\"` would otherwise lose its backslash).
			jsonString = jsonString
				.replaceAll("\\\\", "\\u005c")
				.replaceAll("\\", "\\\\")
				.replaceAll("'", "\\'");
		}

		tree.children.unshift({
			type: "html",
			value: `<script context="module">export const metadata = '${jsonString}';</script>`,
		});
	}

	function isWithinDocBody(node) {
		if (isFragment) {
			return true;
		}
		if (["<!--HF DOCBUILD BODY START-->", "HF_DOC_BODY_START"].includes(node.value)) {
			hfDocBodyStart = true;
			hfDocBodyEnd = false;
			// delete the marker
			if (node.value === "HF_DOC_BODY_START") {
				node.value = "";
			}
		}
		if (["<!--HF DOCBUILD BODY END-->", "HF_DOC_BODY_END"].includes(node.value)) {
			hfDocBodyEnd = true;
			// delete the marker
			if (node.value === "HF_DOC_BODY_END") {
				node.value = "";
			}
		}
		return hfDocBodyStart && !hfDocBodyEnd;
	}

	function onText(node) {
		if (!isWithinDocBody(node)) {
			return;
		}
		node.value = node.value.replaceAll("{", "&#123;");
		node.value = node.value.replaceAll("<", "&#60;");
	}

	/**
	 * A link's URL is stored on the mdast node's `url` property, not in a
	 * child text node, so `onText` never escapes curly braces inside it.
	 * mdsvex then emits the raw braces into the `href`/`src` attribute of the
	 * generated HTML, where Svelte 5 interprets `{...}` as an expression.
	 * During prerendering this throws `ReferenceError: <name> is not defined`
	 * (e.g. for URLs containing OpenAPI path params like `{username}`).
	 * Escaping `{` as an HTML entity keeps the rendered URL identical while
	 * making it inert to the Svelte compiler.
	 */
	function onLink(node) {
		const offset = node.position?.start?.offset ?? -1;
		if (
			!isFragment &&
			(bodyStartOffset === -1 || offset < bodyStartOffset || offset > bodyEndOffset)
		) {
			return;
		}
		if (typeof node.url === "string") {
			node.url = node.url.replaceAll("{", "&#123;");
		}
		if (typeof node.title === "string") {
			node.title = node.title.replaceAll("{", "&#123;");
		}
	}

	function onHtml(node) {
		if (!isWithinDocBody(node)) {
			return;
		}
		const RE_TAG_NAME = /<\/?(\w+)/;
		const match = node.value.match(RE_TAG_NAME);
		const REGEX_VALID_START_END_TAG = /^<(\w+)[^>]*>.*<\/\1>$/s;
		if (match) {
			const tagName = match[1];
			if (!validTags.includes(tagName)) {
				node.value = node.value.replaceAll("<", "&#60;");
			} else if (htmlTags.includes(tagName) && REGEX_VALID_START_END_TAG.test(node.value.trim())) {
				const $ = cheerio.load(node.value);
				// Go through each text node in the HTML and replace "{" with "&#123;"
				$("*")
					.contents()
					.each((index, element) => {
						if (element.type === "text") {
							element.data = element.data.replaceAll("{", "&#123;");
						}
					});
				// Update the remark HTML node with the modified HTML
				node.value = $("body").html();
			}
		}
	}

	function onBlockquote(node) {
		// use github-like admonition syntax
		// see https://github.com/orgs/community/discussions/16925
		const { children: childrenLevel1 } = node;
		if (!childrenLevel1.length || childrenLevel1[0].type !== "paragraph") {
			return;
		}

		const { children: childrenLevel2 } = childrenLevel1[0];
		if (!childrenLevel2.length || childrenLevel2[0].type !== "linkReference") {
			return;
		}

		const TIP_MARKERS = ["note", "tip", "important", "warning", "caution"];
		const { identifier } = childrenLevel2[0];
		if (typeof identifier !== "string") {
			return;
		}
		const markerWithBang = identifier.startsWith("!") ? identifier.slice(1) : identifier;
		const marker = markerWithBang.toLowerCase();
		if (!TIP_MARKERS.includes(marker) && marker !== "agentprompt") {
			return;
		}

		// Map marker to icon component
		const iconMap = {
			note: "IconInfo",
			tip: "IconLightbulb",
			important: "IconMessageSquareWarning",
			warning: "IconTriangleAlert",
			caution: "IconOctagonAlert",
		};
		const iconComponent = iconMap[marker];

		childrenLevel1[0].children = childrenLevel1[0].children.slice(1);
		// a hard line break right after the marker (`> [!NOTE]  `)
		if (childrenLevel1[0].children[0]?.type === "break") {
			childrenLevel1[0].children.shift();
		}
		const [firstChild] = childrenLevel1[0].children;
		if (firstChild && firstChild.type === "text") {
			firstChild.value = firstChild.value.replace(/^\s+/u, "");
			if (!firstChild.value.length) {
				childrenLevel1[0].children.shift();
			}
		}
		if (!childrenLevel1[0].children.length) {
			node.children = node.children.slice(1);
		}

		// Inject icon HTML node at the beginning of the first paragraph
		if (childrenLevel1.length > 0 && childrenLevel1[0].type === "paragraph") {
			const iconNode = {
				type: "html",
				value: `<span class="admonition-icon"><${iconComponent} classNames="w-5 h-5" /></span>`,
			};
			const spanOpen = {
				type: "html",
				value: `<span>`,
			};
			const spanClose = {
				type: "html",
				value: `</span>`,
			};

			childrenLevel1[0].children.unshift(iconNode, spanOpen);
			childrenLevel1[0].children.push(spanClose);
		}

		node.data = node.data || {};
		if (marker === "agentprompt") {
			node.data.hName = "AgentPrompt";
			// copied as markdown rather than rendered text, so link urls, code fences, etc. survive
			// (an empty attribute would reach the component as `true`)
			const source = agentPromptSource(node);
			if (source) {
				node.data.hProperties = { source: btoa(encodeURIComponent(source)) };
			}
			return;
		}
		node.data.hProperties = node.data.hProperties || {};
		const existingClasses = node.data.hProperties.className || [];
		const normalizedClasses = Array.isArray(existingClasses)
			? existingClasses
			: typeof existingClasses === "string"
				? existingClasses.split(/\s+/u).filter(Boolean)
				: [];
		node.data.hProperties.className = Array.from(new Set([...normalizedClasses, marker]));
	}

	/**
	 * The markdown of an `> [!AgentPrompt]` blockquote without its `>` markers and
	 * the marker itself: what readers paste into their coding agent.
	 */
	function agentPromptSource(node) {
		const start = node.position?.start?.offset;
		const end = node.position?.end?.offset;
		if (start === undefined || end === undefined) {
			return "";
		}
		return markdown
			.slice(start, end)
			.replace(/^[ \t]*> ?/gm, "")
			.replace(/^\[!agentprompt\][ \t]*\n?/i, "")
			.trim();
	}
}

/**
 * The remark-parse bundled with mdsvex follows the original Markdown syntax,
 * which allows whitespace (including a line break) between the `[text]` and
 * `[label]` of a full reference link. CommonMark forbids it. So
 * `[!NOTE]\n[Managed accounts](./sso)` was parsed as one `linkReference` with
 * identifier "managed accounts" followed by the text `(./sso)`: the callout
 * marker was lost and the link broken. The same happened in prose, e.g.
 * `[optional] [link](./x)`. Run the `reference` tokenizer in commonmark mode
 * (in that tokenizer, the option only controls this whitespace), so `[text]`
 * stays a shortcut reference and `[link](./x)` is parsed as a link.
 */
function strictReferenceLinks() {
	const tokenizers = this.Parser.prototype.inlineTokenizers;
	const reference = tokenizers.reference;
	function strictReference(eat, value, silent) {
		const options = this.options;
		this.options = { ...options, commonmark: true };
		try {
			return reference.call(this, eat, value, silent);
		} finally {
			this.options = options;
		}
	}
	strictReference.locator = reference.locator;
	tokenizers.reference = strictReference;
}

const _mdsvexPreprocess = mdsvex({
	remarkPlugins: [strictReferenceLinks, treeVisitor],
	extensions: ["svelte"],
	highlight: {
		highlighter: function (code, lang, meta, filename) {
			const wrapCodeBlocks = filesWrappingCodeBlocks.has(filename);
			const REGEX_CODE_INPUT = /^(>>>\s|\.\.\.\s)/m;
			const _highlight = (code) =>
				lang && hljs.getLanguage(lang)
					? hljs.highlight(lang, code, true).value
					: hljs.highlightAuto(code).value;
			const base64 = (val) => btoa(encodeURIComponent(val));
			const escape = (code) =>
				code.replace(/\\/g, "\\\\").replace(/`/g, "\\`").replace(/}/g, "\\}").replace(/\$/g, "\\$");
			const safeLang = lang && /^[\w-]+$/.test(lang) ? lang : "";
			const REGEX_FRAMEWORKS_SPLIT = /\s*===(PT-TF|STRINGAPI-READINSTRUCTION)-SPLIT===\s*/gm;

			// Handle mermaid diagrams
			if (lang === "mermaid") {
				return `
	<MermaidChart code="${base64(code)}" />`;
			}

			code = renderSvelteChars(code);
			if (code.match(REGEX_FRAMEWORKS_SPLIT)) {
				const isPtTf = code.match(REGEX_FRAMEWORKS_SPLIT)[0].includes("PT-TF");
				let [codeGroup1, _, codeGroup2] = code.split(REGEX_FRAMEWORKS_SPLIT);
				const highlightedPt = _highlight(codeGroup1);
				const highlightedTf = _highlight(codeGroup2);
				// filter out outputs if the code was generated interactively
				// `>>> for i in range(5):` becomes `for i in range(5):`
				if (codeGroup1.match(REGEX_CODE_INPUT)) {
					codeGroup1 = codeGroup1
						.split("\n")
						.filter((line) => line.match(REGEX_CODE_INPUT) || !line)
						.map((line) => line.replace(REGEX_CODE_INPUT, ""))
						.join("\n");
				}
				if (codeGroup2.match(REGEX_CODE_INPUT)) {
					codeGroup2 = codeGroup2
						.split("\n")
						.filter((line) => line.match(REGEX_CODE_INPUT) || !line)
						.map((line) => line.replace(REGEX_CODE_INPUT, ""))
						.join("\n");
				}
				return `
	<CodeBlockFw
		group1={{
			id: '${isPtTf ? "pt" : "stringapi"}',
			code: \`${base64(codeGroup1)}\`,
			highlighted: \`${escape(highlightedPt)}\`
		}}
		group2={{
			id: '${isPtTf ? "tf" : "readinstruction"}',
			code: \`${base64(codeGroup2)}\`,
			highlighted: \`${escape(highlightedTf)}\`
		}}
		lang="${safeLang}"
		wrap={${wrapCodeBlocks}}
	/>`;
			} else {
				const highlighted = _highlight(code);
				// filter out outputs if the code was generated interactively
				// `>>> for i in range(5):` becomes `for i in range(5):`
				if (code.match(REGEX_CODE_INPUT)) {
					code = code
						.split("\n")
						.filter((line) => line.match(REGEX_CODE_INPUT) || !line)
						.map((line) => line.replace(REGEX_CODE_INPUT, ""))
						.join("\n");
				}
				return `
	<CodeBlock
		code={\`${base64(code)}\`}
		highlighted={\`${escape(highlighted)}\`}
		lang="${safeLang}"
		wrap={${wrapCodeBlocks}}
	/>`;
			}
		},
	},
});

function escapeSvelteConditionals(code) {
	const REGEX_SVELTE_IF_START = /(\{#if[^}]+\})/g;
	const SVELTE_ELSE = "{:else}";
	const SVELTE_IF_END = "{/if}";
	code = code.replace(REGEX_SVELTE_IF_START, "\n\n$1\n\n");
	code = code.replaceAll(SVELTE_ELSE, `\n\n${SVELTE_ELSE}\n\n`);
	code = code.replaceAll(SVELTE_IF_END, `\n\n${SVELTE_IF_END}\n\n`);
	return code;
}
