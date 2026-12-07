import React, { useEffect, useState } from "react";
import { Icon } from "../components/Icons.jsx";
import { useLang } from "./lang.js";

/**
 * The "How to use" link. Kept apart from HowToUse.jsx (and the translations) so the landing page
 * stays small: in another language the label is translated once the strings have loaded.
 */
export function HowToUseButton({ className = "btn btn-ghost" }) {
  const lang = useLang();
  const [label, setLabel] = useState("How to use");
  useEffect(() => {
    if (lang === "en") {
      setLabel("How to use");
      return undefined;
    }
    let on = true;
    import("./i18n.jsx").then((m) => on && setLabel(m.translate(lang, "How to use"))).catch(() => {});
    return () => {
      on = false;
    };
  }, [lang]);
  return (
    <a className={className} href="#/how">
      <Icon.Search width={15} height={15} /> {label}
    </a>
  );
}
