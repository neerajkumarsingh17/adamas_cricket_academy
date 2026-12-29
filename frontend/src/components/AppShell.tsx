import { useEffect, useRef, useState } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";
import { useAuth } from "../auth/useAuth";
import { FOOTER_LINKS } from "../features/legal/legalPages";
import { hasPerm } from "../lib/permissions";

type NavItem = {
  to: string;
  label: string;
  module: string;
  verb: string;
  selfServiceHidden?: boolean;
};

// `selfServiceHidden` keeps a link out of the nav for Student/Parent even
// though `hasPerm` alone would let it through — they hold `view` scope
// "own" on these modules (docs/03-rbac.md), but the pages behind them
// (StudentListPage, DocumentVerificationQueuePage) are administration
// list/queue screens, not a self-service "mine" view, so surfacing them
// here is confusing rather than useful. Their dashboard already covers
// "my status" and "my documents"; `id-cards` stays since that page (see
// IDCardListPage.tsx) now renders a plain self-service view for them.
const NAV_ITEMS: NavItem[] = [
  {
    to: "/enquiries",
    label: "Enquiries",
    module: "enquiry",
    verb: "view",
    // `student` gained own-scope view here for the direct-admission
    // feature's `GET /admissions/mine` (seed_roles.py's bundled
    // enquiry+admission row) — inert for enquiry itself (no candidate is
    // ever an Enquiry.owner) but `Can` only checks permission presence,
    // not scope, so without this it would show a staff pipeline view that
    // always renders empty for them.
    selfServiceHidden: true,
  },
  { to: "/trials", label: "Trials", module: "trial", verb: "view" },
  {
    to: "/admissions",
    label: "Admissions",
    module: "admission",
    verb: "view",
    // Same own-scope grant as above — `AdmissionViewSet.filter_to_own`
    // returns nothing for this generic list either way; `/my-admission`
    // is the real self-service view for this module.
    selfServiceHidden: true,
  },
  {
    to: "/approvals",
    label: "Approvals",
    // No single (module, verb) covers this link — `/approvals/` itself
    // scopes its list to whatever ApprovalRule.required_role rows the
    // caller holds (apps.core.services.approvals.decidable_by), same as
    // docs/02-api-spec.md describes it. `admission`/`approve` is only used
    // here to keep this a real staff-facing link, hidden from Student/
    // Parent like the other self-service-hidden rows below.
    module: "admission",
    verb: "approve",
    selfServiceHidden: true,
  },
  {
    to: "/students",
    label: "Students",
    module: "students",
    verb: "view",
    selfServiceHidden: true,
  },
  {
    to: "/documents",
    label: "Documents",
    module: "documents",
    verb: "view",
    selfServiceHidden: true,
  },
  {
    to: "/payments",
    label: "Payments",
    // Gated on `add`, not `view` — Student/Parent hold own-scope `view`
    // on `payment` for their own self-service history, which now lives
    // at /my-payments (MyPaymentsPage) and, per child, on
    // ParentChildDetailPage — not this screen, whose record-payment form
    // and settle action are Administration/Accounts-only. Gating the nav
    // link itself on `add` keeps it out of Student/Parent nav even
    // though `view` alone would technically let `Can` render it.
    module: "payment",
    verb: "add",
    selfServiceHidden: true,
  },
  {
    to: "/payments/approvals",
    label: "Payment approvals",
    // Whoever holds payment:approve (Administration, Academy Head — data,
    // not a role check): approve against the bank statement → invoice.
    module: "payment",
    verb: "approve",
    selfServiceHidden: true,
  },
  { to: "/id-cards", label: "ID cards", module: "idcard", verb: "view" },
  // Mark/report/corrections are reached from inside a batch, the way
  // every document action hangs off /documents — one entry, not four.
  {
    to: "/batches",
    label: "Batches",
    module: "batch",
    verb: "view",
    selfServiceHidden: true,
  },
  {
    to: "/roles-permissions",
    label: "Roles",
    module: "iam",
    verb: "view",
    selfServiceHidden: true,
  },
];

// The header groups related screens into dropdowns so it stays one tidy
// row. A group shows only the links the user may open; a group with a
// single allowed link renders as that plain link.
const NAV_GROUPS: { label: string; paths: string[] }[] = [
  {
    label: "Admissions",
    paths: ["/enquiries", "/trials", "/admissions", "/approvals"],
  },
  {
    label: "Students",
    paths: ["/students", "/documents", "/id-cards", "/batches"],
  },
  { label: "Payments", paths: ["/payments", "/payments/approvals"] },
  { label: "Settings", paths: ["/roles-permissions"] },
];

function NavDropdown({ label, items }: { label: string; items: NavItem[] }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const location = useLocation();
  const active = items.some(
    (item) =>
      location.pathname === item.to ||
      location.pathname.startsWith(`${item.to}/`),
  );

  // Close on navigation, outside click and Escape.
  useEffect(() => setOpen(false), [location.pathname]);
  useEffect(() => {
    if (!open) return;
    function onPointer(e: MouseEvent) {
      if (ref.current && !ref.current.contains(e.target as Node))
        setOpen(false);
    }
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") setOpen(false);
    }
    document.addEventListener("mousedown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className={`flex items-center gap-1 rounded-md px-3 py-1.5 text-sm font-medium transition-colors ${
          active
            ? "bg-brand-600 text-white"
            : open
              ? "bg-brand-50 text-brand-700"
              : "text-gray-600 hover:bg-brand-50 hover:text-brand-700"
        }`}
      >
        {label}
        <svg
          viewBox="0 0 20 20"
          fill="currentColor"
          aria-hidden="true"
          className={`h-4 w-4 transition-transform ${open ? "rotate-180" : ""}`}
        >
          <path
            fillRule="evenodd"
            d="M5.23 7.21a.75.75 0 0 1 1.06.02L10 11.06l3.71-3.83a.75.75 0 1 1 1.08 1.04l-4.25 4.39a.75.75 0 0 1-1.08 0L5.21 8.27a.75.75 0 0 1 .02-1.06Z"
            clipRule="evenodd"
          />
        </svg>
      </button>
      {open && (
        <div
          role="menu"
          className="absolute left-0 top-full z-50 mt-1 min-w-[200px] rounded-lg border border-gray-200 bg-white p-1 shadow-lg"
        >
          {items.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end
              role="menuitem"
              className={({ isActive }) =>
                `block rounded-md px-3 py-2 text-sm transition-colors ${
                  isActive
                    ? "bg-brand-50 font-semibold text-brand-700"
                    : "text-gray-700 hover:bg-gray-50 hover:text-brand-700"
                }`
              }
            >
              {item.label}
            </NavLink>
          ))}
        </div>
      )}
    </div>
  );
}

function linkClass({ isActive }: { isActive: boolean }) {
  return `rounded-md px-3 py-1.5 text-sm font-medium transition-colors ${
    isActive
      ? "bg-brand-600 text-white"
      : "text-gray-600 hover:bg-brand-50 hover:text-brand-700"
  }`;
}

// Same shape as linkClass, but a full-width row (44px tap target) for the
// mobile dropdown panel instead of an inline pill — the desktop nav's
// px-3 py-1.5 pills are fine spaced out horizontally, but stacked
// vertically at that size they read as a cramped list, not a menu.
function mobileLinkClass({ isActive }: { isActive: boolean }) {
  return `flex min-h-[44px] items-center rounded-md px-3 text-sm font-medium transition-colors ${
    isActive
      ? "bg-brand-600 text-white"
      : "text-gray-700 hover:bg-brand-50 hover:text-brand-700"
  }`;
}

export function AppShell() {
  const { me, logout } = useAuth();
  const [menuOpen, setMenuOpen] = useState(false);
  const isParent = me?.roles.some((r) => r.code === "parent") ?? false;
  const isStudent = me?.roles.some((r) => r.code === "student") ?? false;
  const isSelfService = isParent || isStudent;

  const visibleItems = NAV_ITEMS.filter(
    (item) =>
      !(item.selfServiceHidden && isSelfService) &&
      hasPerm(me, item.module, item.verb),
  );
  const groups = NAV_GROUPS.map((group) => ({
    label: group.label,
    items: group.paths
      .map((path) => visibleItems.find((item) => item.to === path))
      .filter((item): item is NavItem => item !== undefined),
  })).filter((group) => group.items.length > 0);

  return (
    <div className="flex min-h-screen flex-col bg-gray-50">
      <nav className="relative border-b border-gray-200 bg-white px-4 py-2 shadow-sm">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-2">
          <div className="flex items-center gap-4">
            <span className="flex items-center gap-2 text-sm font-bold tracking-tight text-brand-700">
              <img
                src="/aca-logo.png"
                alt="Adamas Cricket Academy"
                className="h-8 w-8 shrink-0 sm:h-9 sm:w-9"
              />
              <span className="hidden sm:inline">Adamas Cricket Academy</span>
              <span className="sm:hidden">ACA</span>
            </span>

            {/* lg+: the full link set inline, same as before. Below lg it
                collapses into the hamburger panel instead of wrapping into
                a multi-row wall of pills. */}
            <div className="hidden items-center gap-1 lg:flex">
              <NavLink to="/dashboard" className={linkClass}>
                Dashboard
              </NavLink>
              {groups.map((group) =>
                group.items.length === 1 ? (
                  <NavLink
                    key={group.label}
                    to={group.items[0].to}
                    end
                    className={linkClass}
                  >
                    {group.items[0].label}
                  </NavLink>
                ) : (
                  <NavDropdown
                    key={group.label}
                    label={group.label}
                    items={group.items}
                  />
                ),
              )}
              {isParent && (
                <>
                  <NavLink to="/parent/children" className={linkClass}>
                    My children
                  </NavLink>
                  <NavLink to="/parent/payments" className={linkClass}>
                    Payments
                  </NavLink>
                </>
              )}
              {isStudent && (
                <>
                  <NavLink to="/my-admission" className={linkClass}>
                    My admission
                  </NavLink>
                  <NavLink to="/my-payments" className={linkClass}>
                    My payments
                  </NavLink>
                </>
              )}
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => void logout()}
              className="rounded-md border border-gray-300 px-3 py-1 text-xs font-medium text-gray-600 hover:border-red-200 hover:bg-red-50 hover:text-red-700"
            >
              Sign out
            </button>
            <button
              type="button"
              onClick={() => setMenuOpen((v) => !v)}
              aria-label={menuOpen ? "Close menu" : "Open menu"}
              aria-expanded={menuOpen}
              className="flex h-9 w-9 items-center justify-center rounded-md border border-gray-300 text-gray-600 hover:bg-gray-50 lg:hidden"
            >
              {menuOpen ? (
                <svg
                  viewBox="0 0 24 24"
                  className="h-5 w-5"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth={2}
                >
                  <path strokeLinecap="round" d="M6 6l12 12M18 6L6 18" />
                </svg>
              ) : (
                <svg
                  viewBox="0 0 24 24"
                  className="h-5 w-5"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth={2}
                >
                  <path strokeLinecap="round" d="M4 7h16M4 12h16M4 17h16" />
                </svg>
              )}
            </button>
          </div>
        </div>

        {menuOpen && (
          <div className="absolute inset-x-0 top-full z-40 border-b border-gray-200 bg-white px-4 pb-3 shadow-lg lg:hidden">
            <div className="mx-auto flex max-w-7xl flex-col gap-0.5 pt-2">
              <NavLink
                to="/dashboard"
                className={mobileLinkClass}
                onClick={() => setMenuOpen(false)}
              >
                Dashboard
              </NavLink>
              {groups.map((group) => (
                <div key={group.label} className="mt-2">
                  {group.items.length > 1 && (
                    <p className="px-3 pb-1 text-[11px] font-semibold uppercase tracking-wider text-gray-400">
                      {group.label}
                    </p>
                  )}
                  {group.items.map((item) => (
                    <NavLink
                      key={item.to}
                      to={item.to}
                      end
                      className={mobileLinkClass}
                      onClick={() => setMenuOpen(false)}
                    >
                      {item.label}
                    </NavLink>
                  ))}
                </div>
              ))}
              {isParent && (
                <>
                  <NavLink
                    to="/parent/children"
                    className={mobileLinkClass}
                    onClick={() => setMenuOpen(false)}
                  >
                    My children
                  </NavLink>
                  <NavLink
                    to="/parent/payments"
                    className={mobileLinkClass}
                    onClick={() => setMenuOpen(false)}
                  >
                    Payments
                  </NavLink>
                </>
              )}
              {isStudent && (
                <>
                  <NavLink
                    to="/my-admission"
                    className={mobileLinkClass}
                    onClick={() => setMenuOpen(false)}
                  >
                    My admission
                  </NavLink>
                  <NavLink
                    to="/my-payments"
                    className={mobileLinkClass}
                    onClick={() => setMenuOpen(false)}
                  >
                    My payments
                  </NavLink>
                </>
              )}
            </div>
          </div>
        )}
      </nav>
      <div className="flex-1">
        <Outlet />
      </div>
      <footer className="border-t border-gray-200 bg-white">
        <div className="mx-auto flex max-w-7xl flex-col gap-3 px-4 py-4 text-xs text-gray-500 md:flex-row md:items-center md:justify-between">
          <nav
            aria-label="Policies and help"
            className="flex flex-wrap gap-x-4 gap-y-2"
          >
            {FOOTER_LINKS.map((page) => (
              <Link
                key={page.path}
                to={page.path}
                className="hover:text-brand-700 hover:underline"
              >
                {page.title}
              </Link>
            ))}
          </nav>
          <p>© {new Date().getFullYear()} Adamas Cricket Academy</p>
        </div>
      </footer>
    </div>
  );
}
