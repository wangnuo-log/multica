import { BoardFinance, InvoiceBoardPage } from "@multica/views/board";

export default function BoardPage() {
  const registration = process.env.PI_FINANCE_REGISTRATION === "1";
  const overview = process.env.PI_FINANCE_OVERVIEW === "1";
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {(registration || overview) && <BoardFinance registration={registration} overview={overview} />}
      <InvoiceBoardPage />
    </div>
  );
}
