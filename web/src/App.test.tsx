import { render, screen } from '@testing-library/react'
import { expect, test } from 'vitest'

import { App } from './App'

test('ツールの名前を表示する', () => {
  render(<App />)
  expect(screen.getByText('確定申告ツール')).toBeInTheDocument()
})
