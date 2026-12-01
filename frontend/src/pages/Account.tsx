import { PageHeader } from "../components/PageHeader";

export default function Account() {
  return (
    <PageHeader title="Account" back={{ to: "/accounts", label: "Accounts" }}
      crumbs={[{ label: "Accounts", to: "/accounts" }]} />
  );
}
