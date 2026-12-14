import { useEffect } from "react";

interface PageMetadataOptions {
  title: string;
  description: string;
  ogTitle?: string;
  ogDescription?: string;
}

function upsertMetaTag(
  attributeName: "name" | "property",
  attributeValue: string,
  content: string,
): void {
  if (typeof document === "undefined") {
    return;
  }

  const selector = `meta[${attributeName}="${attributeValue}"]`;
  let element = document.head.querySelector<HTMLMetaElement>(selector);
  if (!element) {
    element = document.createElement("meta");
    element.setAttribute(attributeName, attributeValue);
    document.head.appendChild(element);
  }
  element.setAttribute("content", content);
}

/**
 * Updates document title and standard description / Open Graph metadata tags per route.
 */
export function usePageMetadata({
  title,
  description,
  ogTitle,
  ogDescription,
}: PageMetadataOptions): void {
  const resolvedOgTitle = ogTitle ?? title;
  const resolvedOgDescription = ogDescription ?? description;

  useEffect(() => {
    if (typeof document === "undefined") {
      return;
    }
    document.title = title;
    upsertMetaTag("name", "description", description);
    upsertMetaTag("property", "og:title", resolvedOgTitle);
    upsertMetaTag("property", "og:description", resolvedOgDescription);
  }, [title, description, resolvedOgTitle, resolvedOgDescription]);
}
