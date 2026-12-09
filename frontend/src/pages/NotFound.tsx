import { Link } from "react-router-dom";
import { EmptyState } from "../components/EmptyState";

export default function NotFound() {
  return <EmptyState title="Page not found" message="This page does not exist." action={<Link to="/how-it-works" className="text-primary underline">Go to How It Works</Link>} />;
}
