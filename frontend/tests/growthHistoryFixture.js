export function growthHistoryResponse(path, sessions) {
  const { pathname, searchParams } = new URL(path, 'http://localhost')
  const page = Number(searchParams.get('page'))
  const size = Number(searchParams.get('pageSize'))
  const items = sessions.map(session => ({
    storybookId: session.storyVersionId || 88, childProfileId: Number(searchParams.get('childProfileId')),
    lastReadAt: '2026-12-01T12:00:00Z', title: '测试绘本', mode: 'PARENT_CHILD',
    pageCount: session.visitedPageNumbers?.length || 0, ...session,
  }))
  if (pathname === '/reading-history/books') {
    const books = new Set(items.map(item => item.storybookId)).size
    const statusCounts = Object.fromEntries(['CREATED', 'IN_PROGRESS', 'FINISHED', 'INTERRUPTED'].map(status =>
      [status, items.filter(item => item.status === status).length]))
    return { data: { items: [], page, hasMore: false,
      summary: { sessions: items.length, books, readBooks: books, statusCounts, topBooks: [],
        finished: statusCounts.FINISHED, finishedLast7Days: statusCounts.FINISHED,
        readingLast30Days: items.filter(item => item.status !== 'CREATED').length,
        reports: items.filter(item => item.reportStatus === 'READY').length,
        pages: items.reduce((count, item) => count + item.pageCount, 0) } } }
  }
  return { data: { items: items.slice((page - 1) * size, page * size), page, hasMore: items.length > page * size } }
}
