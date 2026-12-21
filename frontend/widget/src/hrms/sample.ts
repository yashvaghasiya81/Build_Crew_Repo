// CubexHR sample content (spec 007 FR-009). Every value here is fixed, made-up page content,
// the same for every employee; only the name and work email come from the signed-in account.
// Nothing here is sent to the API or an LLM.

export const COMPANY = "Cubegle Technologies";
export const HRMS_NAME = "CubexHR";

export const SAMPLE = {
  designation: "ETL Developer",
  department: "ETL Development",
  employeeId: "EMP010",
  joined: "16 Jan 2023",
  joinedShort: "Jan 2023",
  type: "Full-time",
  role: "Employee",
  stage: "Confirmed",
  phone: "+91 81603 94827",
  dob: "21 Apr 1999",
  manager: "Samim (EMP003)",
  shift: { start: "09:00", end: "18:00", targetHours: 9 },
  projects: [
    { name: "Aqua Data Warehouse", role: "ETL developer", status: "Active" },
    { name: "Payroll Sync", role: "Contributor", status: "Active" },
    { name: "HR Analytics", role: "Contributor", status: "On hold" },
  ],
  lastDays: [
    { day: "Mon", late: false },
    { day: "Tue", late: false },
    { day: "Wed", late: true },
    { day: "Thu", late: false },
    { day: "Fri", late: false },
  ],
};

/** "alice.smith@x.com" → "Alice"; null when the email has no readable name part. */
export function displayName(email: string): string | null {
  const first = email.split("@")[0]?.split(/[._-]/)[0] ?? "";
  if (!/^[a-z]+$/i.test(first)) return null;
  return first.charAt(0).toUpperCase() + first.slice(1).toLowerCase();
}

/** Avatar letters: first letter of the name, else of the email. */
export function initials(email: string): string {
  const name = displayName(email);
  return (name ?? email).charAt(0).toUpperCase() || "?";
}

/** Good morning (before 12), afternoon (before 17), evening. */
export function dayGreeting(now: Date): string {
  const h = now.getHours();
  if (h < 12) return "Good morning";
  if (h < 17) return "Good afternoon";
  return "Good evening";
}

export function minutesOf(hhmm: string): number {
  const [h, m] = hhmm.split(":").map(Number);
  return h * 60 + m;
}

export function formatDate(d: Date, opts: Intl.DateTimeFormatOptions): string {
  return d.toLocaleDateString("en-GB", opts);
}

export function formatTime(d: Date): string {
  return d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
}
