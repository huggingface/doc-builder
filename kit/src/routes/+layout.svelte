
<script lang="ts">
	import { onMount } from "svelte";
	import { afterNavigate, beforeNavigate, onNavigate } from "$app/navigation";
	import { version } from "$app/environment";
	import { base } from "$app/paths";
	import { getHfDocFullPath } from "$lib/hfDocPaths.js";
	import { copyKatexAsTex } from "$lib/copyKatexAsTex";
	import type { RawChapter } from "./endpoints/toc/+server";
	import "../app.css";

	let { data, children } = $props();
	let toc = $derived((data.toc ?? []) as RawChapter[]);

	onMount(() => {
		document.addEventListener("copy", copyKatexAsTex);
		return () => document.removeEventListener("copy", copyKatexAsTex);
	});

	/**
	 * Shorthand hf doc links (e.g. /docs/lib/page) should partial-load like
	 * internal routes while keeping the shorthand URL in the address bar —
	 * the behavior of the old `svelteKitCustomClient` fork.
	 * SvelteKit treats URLs that don't start with the app's base path as
	 * external before it consults the `reroute` hook (src/hooks.js), so:
	 *  1. on click, momentarily expand the anchor's pathname to the full path
	 *     so SvelteKit's own click handler resolves it as an internal route,
	 *  2. after the navigation completes, restore the shorthand URL in the
	 *     history entry.
	 * Caveat: going back/forward onto a shorthand history entry falls back to
	 * a full page load (the server serves the same page at shorthand URLs).
	 */
	let pendingShorthand: { href: string; fullPath: string } | null = null;

	onMount(() => {
		const canonicalizeDocLinks = (event: MouseEvent) => {
			// same conditions as SvelteKit's click handler: plain left-clicks only,
			// so that e.g. cmd/ctrl-click opens the shorthand URL in a new tab
			if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
				return;
			}
			const anchor = (event.target as Element | null)?.closest("a");
			if (!anchor || anchor.origin !== location.origin || anchor.target) return;
			const shorthandPathname = anchor.pathname;
			const fullPath = getHfDocFullPath(shorthandPathname);
			if (fullPath && fullPath !== shorthandPathname) {
				pendingShorthand = { href: anchor.href, fullPath };
				anchor.pathname = fullPath;
				// restore the DOM link once SvelteKit's handler has read it
				setTimeout(() => {
					anchor.pathname = shorthandPathname;
				});
			}
		};
		document.addEventListener("click", canonicalizeDocLinks, { capture: true });
		return () => document.removeEventListener("click", canonicalizeDocLinks, { capture: true });
	});

	afterNavigate((navigation) => {
		if (
			pendingShorthand &&
			navigation.type === "link" &&
			navigation.to?.url.pathname === pendingShorthand.fullPath
		) {
			history.replaceState(history.state, "", pendingShorthand.href);
		}
		pendingShorthand = null;
	});

	/**
	 * Client-side navigation is only safe between pages rendered by the same
	 * build. With the page cache (src/doc_builder/build_cache.py), a reused
	 * page keeps loading the client app of the older build that rendered it,
	 * and that client carries its own compiled copy of every page it rendered,
	 * including pages that changed since. Each build writes
	 * `_app/page-builds.json` (`{route: build version}`), so when the target
	 * page was rendered by another build, load it from the server instead.
	 */
	let pageBuilds: Promise<Record<string, string | null> | null> | null = null;

	function fetchPageBuilds(): Promise<Record<string, string | null> | null> {
		// revalidated on every navigation (a 304 when unchanged), so builds
		// deployed while this tab was open are taken into account
		return fetch(`${base}/_app/page-builds.json`, { cache: "no-cache" })
			.then((res) => (res.ok ? res.json() : null))
			.catch(() => null);
	}

	beforeNavigate(({ to, willUnload }) => {
		// fetch while SvelteKit loads the target route
		pageBuilds = !import.meta.env.DEV && !willUnload && to?.route.id ? fetchPageBuilds() : null;
	});

	onNavigate(async ({ from, to }) => {
		if (import.meta.env.DEV || !from || !to?.route.id || from.url.pathname === to.url.pathname) {
			return;
		}
		const builds = await (pageBuilds ?? fetchPageBuilds());
		if (builds?.[to.route.id.slice(1)] === version) return;
		// The target page was rendered by another build (or the map is missing):
		// load it from the server. SvelteKit has already pushed the target URL, so
		// first put back the URL of the page still on screen: `location.replace`
		// then does a full load replacing that history entry, with fresh scroll
		// state, instead of a same-document jump for `#anchor` targets.
		const href = pendingShorthand?.fullPath === to.url.pathname ? pendingShorthand.href : to.url.href;
		history.replaceState(history.state, "", from.url.href);
		location.replace(href);
		// never settle, so SvelteKit doesn't render its stale copy meanwhile
		return new Promise<never>(() => {});
	});
</script>

{#if !import.meta.env.DEV}
	{@render children?.()}
{:else}
	<style>
		body,
		html {
			padding: 0;
			margin: 0;
		}
	</style>
	<div
		class="flex"
	>
		<div class="w-[270px] 2xl:w-[300px] hidden md:block border-r-2 shrink-0">
			<ul class="pt-2 flex flex-col pl-3 w-full">
				{#each toc as section}
					{#if section.local}
						<a
							role="navigation"
							class="block text-gray-500 pr-2 hover:text-black dark:hover:text-gray-300 py-1"
							href="{base}/{section.local.replace(/\bindex$/, '')}">{section.title}</a
						>
					{:else}
						<span
						role="navigation"
						class="opacity-50 text-lg block text-gray-500 pr-2 hover:text-black dark:hover:text-gray-300 py-1"
						>{section.title}</span>
					{/if}
				{/each}
			</ul>
		</div>
		<div class="px-4 pt-3 grow">
			<div class="prose prose-doc dark:prose-light max-w-4xl mx-auto break-words relative">
				{@render children?.()}
			</div>
		</div>
		<div class="w-[270px] 2xl:w-[305px] hidden lg:block border-l-2 shrink-0 opacity-50 p-4">
			Sub side menu
		</div>
	</div>
{/if}
