/**
 * Static sample data copied from the design. UI-only: replaced by real API
 * calls in later phases. All names and companies are fictional.
 */

export type Severity = "high" | "medium" | "low";

export const company = {
  name: "Kestrel Lane Supply Co.",
  controller: "Adaeze Okafor",
  lastSync: "today 6:42 AM",
  transactionCount: "4,012",
};

export const currentUser = {
  name: "Adaeze Okafor",
  firstName: "Adaeze",
  access: "admin" as "admin" | "staff",
  title: "Controller",
};

export const flagCounts = { open: 16, confirmed: 41, dismissed: 63 };

export const overviewStats = [
  { label: "Open flags", value: "16", detail: "2 High · 5 Medium · 9 Low" },
  { label: "Transactions reviewed", value: "4,012", detail: "Dec 2025 to Dec 2026" },
  { label: "Last full scan", value: "Mon", detail: "Dec 7, 7:05 AM by Priya Raman" },
  { label: "Payment run today", value: "2 held", detail: "Bills with open High flags (FIN-10)" },
];

export type FlagSummary = {
  id: string;
  severity: Severity;
  title: string;
  date: string;
  subject: string;
  context: string;
  amount: string;
};

export const openFlags: FlagSummary[] = [
  {
    id: "f1",
    severity: "high",
    title: "Possible duplicate payment",
    date: "Dec 7",
    subject: "Midwest Paper Products · $4,250.00",
    context: "Midwest Paper Products · Bill 88412-A · FIN-02, Section 2",
    amount: "$4,250.00",
  },
  {
    id: "f2",
    severity: "high",
    title: "Payment split to stay under approval limit",
    date: "Dec 8",
    subject: "Tri-County Fleet Parts · 2 × $4,880.00",
    context: "Tri-County Fleet Parts · 2 payments on Dec 8 · FIN-01, Section 3",
    amount: "$9,760.00",
  },
  {
    id: "f3",
    severity: "medium",
    title: "First payment to a new vendor",
    date: "Dec 4",
    subject: "Brightline Janitorial Equipment · $2,980.00",
    context: "Brightline Janitorial Equipment · no W-9 on file · VEN-01, Section 4",
    amount: "$2,980.00",
  },
  {
    id: "f4",
    severity: "medium",
    title: "Marketing over monthly budget",
    date: "Dec 3",
    subject: "117% of $2,000 · Riverbank Print and Signs",
    context: "$2,340 of $2,000 this month (117%) · FIN-04, Section 3",
    amount: "$2,340.00",
  },
  {
    id: "f5",
    severity: "low",
    title: "Unusual amount for this vendor",
    date: "Nov 28",
    subject: "Michiana Power and Gas · 3.4 × usual",
    context: "Michiana Power and Gas · 3.4 × usual amount",
    amount: "$2,615.40",
  },
  {
    id: "f6",
    severity: "low",
    title: "Round amount from this vendor",
    date: "Nov 21",
    subject: "Lakeside Safety Supply · $3,000.00",
    context: "Lakeside Safety Supply · vendor never bills round numbers",
    amount: "$3,000.00",
  },
];

/** Detail for the first flag only; other flags reuse it until real data exists. */
export const flagDetail = {
  meta: "Found by event check · Dec 7, 9:14 AM · Reviewer: Adaeze Okafor, today",
  explanation:
    'Bill MPP-88412-A has the same vendor and amount as bill MPP-88412, which was paid on Dec 3. The reference differs only by the "-A" suffix. The new bill is not yet approved, so it can still be kept out of today\'s payment run.',
  original: {
    label: "Bill MPP-88412",
    lines: ["Date 2026-11-03 · $4,250.00", "Entered by Luis Ortega", "Approved by Adaeze Okafor"],
    status: "Paid Dec 3 by ACH",
  },
  flagged: {
    label: "Bill MPP-88412-A",
    lines: ["Date 2026-12-07 · $4,250.00", "Entered by Luis Ortega", "Approved by: pending"],
    status: "Unpaid · due Jan 6",
  },
  citation: {
    source: "FIN-02, Section 2",
    quote:
      "Before saving, search QuickBooks for the same vendor and amount in the last 60 days. If a possible match exists, stop and check with Priya Raman before entering it.",
  },
  nextSteps: {
    source: "FIN-03, Section 2",
    steps: [
      "Compare the two bills and the attached invoices.",
      "If they are the same invoice, remove MPP-88412-A from today's payment list.",
      "Void it in QuickBooks with a memo. Bills are voided, not deleted.",
      'Confirm this flag with a note, for example "Duplicate of MPP-88412, voided before payment."',
    ],
  },
};

export type Transaction = {
  date: string;
  type: string;
  party: string;
  category: string;
  amount: string;
  ref: string;
  enteredBy: string;
  approvedBy: string[];
  flag?: { severity: Severity; label: string };
};

export const transactions: Transaction[] = [
  { date: "2026-12-08", type: "Expense", party: "Tri-County Fleet Parts", category: "Vehicle Fuel and Maintenance", amount: "$4,880.00", ref: "TCF-4471", enteredBy: "Priya Raman", approvedBy: ["Adaeze Okafor"], flag: { severity: "high", label: "Split" } },
  { date: "2026-12-08", type: "Expense", party: "Tri-County Fleet Parts", category: "Vehicle Fuel and Maintenance", amount: "$4,880.00", ref: "TCF-4472", enteredBy: "Priya Raman", approvedBy: ["Adaeze Okafor"], flag: { severity: "high", label: "Split" } },
  { date: "2026-12-07", type: "Bill", party: "Midwest Paper Products", category: "Inventory Purchases", amount: "$4,250.00", ref: "MPP-88412-A", enteredBy: "Luis Ortega", approvedBy: [], flag: { severity: "high", label: "Duplicate" } },
  { date: "2026-12-04", type: "Bill", party: "Brightline Janitorial Equipment", category: "Inventory Purchases", amount: "$2,980.00", ref: "BJE-1102", enteredBy: "Luis Ortega", approvedBy: ["Adaeze Okafor"], flag: { severity: "medium", label: "New vendor" } },
  { date: "2026-12-03", type: "BillPayment", party: "Midwest Paper Products", category: "", amount: "$4,250.00", ref: "Pays MPP-88412", enteredBy: "Priya Raman", approvedBy: ["Adaeze Okafor"] },
  { date: "2026-12-03", type: "Expense", party: "Riverbank Print and Signs", category: "Marketing", amount: "$1,140.00", ref: "RPS-0388", enteredBy: "Priya Raman", approvedBy: ["Adaeze Okafor"], flag: { severity: "medium", label: "Budget" } },
  { date: "2026-12-02", type: "Bill", party: "Lakeshore Property Group", category: "Rent", amount: "$12,500.00", ref: "LPG-2026-12", enteredBy: "Luis Ortega", approvedBy: ["Adaeze Okafor", "Daniel Whitaker"] },
  { date: "2026-12-01", type: "Payment", party: "Riverside Unified Schools", category: "", amount: "$6,840.00", ref: "Pays INV-10457", enteredBy: "Priya Raman", approvedBy: [] },
  { date: "2026-11-30", type: "Bill", party: "Michiana Power and Gas", category: "Utilities", amount: "$2,615.40", ref: "MPG-55190", enteredBy: "Luis Ortega", approvedBy: ["Adaeze Okafor"] },
  { date: "2026-11-30", type: "Invoice", party: "Northfield Dental Group", category: "", amount: "$1,284.75", ref: "INV-10502", enteredBy: "Priya Raman", approvedBy: [] },
];

export const uploadPreview = {
  fileName: "kestrel_transactions_2026.xlsx",
  fileMeta: "4,017 rows · uploaded today 7:02 AM",
  ready: "4,012",
  errorCount: 3,
  repeatCount: 2,
  errors: [
    { row: "118", txnId: "KL-000217", column: "date", problem: "Date is missing. Use YYYY-MM-DD." },
    { row: "2,904", txnId: "KL-003003", column: "type", problem: '"Bil" is not a type. Use Bill, BillPayment, Expense, Invoice, Payment or Deposit.' },
    { row: "3,377", txnId: "KL-003476", column: "approved_by", problem: "Missing approver. Money going out needs approved_by (FIN-01, Section 5)." },
  ],
  repeated:
    "Rows 1,402 and 1,403 have the same vendor, amount, reference and date: Midwest Paper Products, $4,250.00, MPP-88412, 2026-11-03.",
};

export const users = [
  { name: "Adaeze Okafor", access: "Admin", lastSignIn: "Today 6:58 AM" },
  { name: "Priya Raman", access: "Staff", lastSignIn: "Today 7:20 AM" },
  { name: "Luis Ortega", access: "Staff", lastSignIn: "Today 7:41 AM" },
  { name: "Daniel Whitaker", access: "Staff", lastSignIn: "Dec 8" },
  { name: "Marcus Bello", access: "Staff", lastSignIn: "Dec 4" },
];

export const onboarding = {
  welcome: `Welcome to Kestrel Lane, ${currentUser.firstName}. I answer from the company SOPs and show which section each answer comes from.`,
  roles: ["Bills and payments", "Managing a team", "Warehouse and delivery"],
  chosenRole: "Bills and payments",
  intro: "Here is your first week as Accounts Payable Clerk.",
  day1: [
    "Read ONB-01 and ONB-02",
    "Request QuickBooks and Back Office access from Adaeze Okafor",
    "Read FIN-01 and FIN-02",
  ],
  week1: [
    "Shadow Priya Raman through the Thursday payment run",
    "Practice confirming and dismissing flags with a reason",
  ],
  source: "ONB-03, Section 3",
  documentCount: 19,
};
