import { createBrowserRouter, RouterProvider } from "react-router"
import { CastPage } from "@/pages/cast"
import { ExportPage } from "@/pages/export"
import { LipsyncPage } from "@/pages/lipsync"
import { NotFoundPage, RouteError } from "@/pages/not-found"
import { ProgressPage } from "@/pages/progress"
import { ProjectIndex, ProjectLayout } from "@/pages/project-layout"
import { ProjectsPage } from "@/pages/projects"
import { ReviewPage } from "@/pages/review"
import { SettingsPage } from "@/pages/settings"

const router = createBrowserRouter([{
  errorElement: <RouteError />,
  children: [
    { path: "/", element: <ProjectsPage /> },
    { path: "/settings", element: <SettingsPage /> },
    {
      path: "/p/:name",
      element: <ProjectLayout />,
      children: [
        { index: true, element: <ProjectIndex /> },
        { path: "progress", element: <ProgressPage /> },
        { path: "review", element: <ReviewPage /> },
        { path: "cast", element: <CastPage /> },
        { path: "lipsync", element: <LipsyncPage /> },
        { path: "export", element: <ExportPage /> },
      ],
    },
    { path: "*", element: <NotFoundPage /> },
  ],
}])

export default function App() {
  return <RouterProvider router={router} />
}
