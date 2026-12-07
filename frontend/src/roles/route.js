import { useEffect, useState } from "react";

/** Hash routes: #/tech/101, #/manager/201, #/c/<private token>, #/live, #/story, #/ (sign-in). */
export function parseRoute(hash = window.location.hash) {
  const [, role = "", id = "", view = ""] = hash.replace(/^#/, "").split("?")[0].split("/");
  const full = view === "full"; // #/tech/101/full: the app at full size on a computer (tablet layout), no phone frame
  if (role === "c") return { role, id: id || null, full }; // a customer's link: a random code, not a number
  return { role, id: id ? Number(id) : null, full };
}

export function useRoute() {
  const [route, setRoute] = useState(parseRoute());
  useEffect(() => {
    const on = () => setRoute(parseRoute());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return route;
}

export function go(path) {
  window.location.hash = path;
}
