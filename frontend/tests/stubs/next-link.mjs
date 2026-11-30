/**
 * Test stub for `next/link`.
 *
 * `next/link` cannot be resolved outside the Next.js bundler, and the boundary
 * components only need an anchor with an href. Rendering a plain `<a>` keeps the
 * markup assertions meaningful without pulling in Next's runtime.
 */

import * as React from "react";

const Link = React.forwardRef(function Link(props, ref) {
  const { href, children, prefetch, replace, scroll, ...rest } = props;
  void prefetch; void replace; void scroll;
  const url = href && typeof href === "object" ? href.pathname ?? "#" : href;
  return React.createElement("a", { ...rest, href: url, ref }, children);
});

export default Link;
