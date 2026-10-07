import { Link } from "react-router";
import { PageHeader } from "../components/PageHeader";

export default function NotFound() {
  return (
    <>
      <PageHeader title="Page not found" />
      <Link to="/" className="text-sky-700 underline">Back to the dashboard</Link>
    </>
  );
}
