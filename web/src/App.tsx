import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createBrowserRouter, Navigate, RouterProvider } from 'react-router'

import { ApiError } from './api/client'
import { AssetsPage } from './books/Assets'
import { DocumentsPage } from './books/Documents'
import { HomePage } from './books/Home'
import { ImportsPage } from './books/Imports'
import { InvoicesPage } from './books/Invoices'
import { JournalPage } from './books/Journal'
import { MastersPage } from './books/Masters'
import { ReportsPage } from './books/Reports'
import { SettlementPage } from './books/Settlement'
import { TransactionsPage } from './books/Transactions'
import { YearPage } from './books/Year'
import { FilingShell } from './filing/Shell'
import { FilingYearPage } from './filing/Year'
import { Shell } from './Shell'

const router = createBrowserRouter([
  { path: '/', element: <Navigate to="/books" replace /> },
  {
    path: '/books',
    element: <Shell />,
    children: [
      { index: true, element: <HomePage /> },
      { path: 'imports', element: <ImportsPage /> },
      { path: 'transactions', element: <TransactionsPage /> },
      { path: 'journal-entries', element: <JournalPage /> },
      { path: 'invoices', element: <InvoicesPage /> },
      { path: 'settlements', element: <SettlementPage /> },
      { path: 'documents', element: <DocumentsPage /> },
      { path: 'assets', element: <AssetsPage /> },
      { path: 'reports', element: <ReportsPage /> },
      { path: 'years/:year', element: <YearPage /> },
      { path: 'masters', element: <MastersPage /> },
    ],
  },
  {
    path: '/filing',
    element: <FilingShell />,
    children: [
      { index: true, element: null },
      { path: 'years/:year', element: <FilingYearPage /> },
      { path: 'tax-rules', element: null },
    ],
  },
  { path: '*', element: <Navigate to="/books" replace /> },
])

const client = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 10_000,
      retry: (count, error) => count < 1 && !(error instanceof ApiError && error.body.status < 500),
    },
  },
})

export function App() {
  return (
    <QueryClientProvider client={client}>
      {/* 移る前の画面を残さない。残すと、前の取引を操作できてしまう */}
      <RouterProvider router={router} useTransitions={false} />
    </QueryClientProvider>
  )
}
