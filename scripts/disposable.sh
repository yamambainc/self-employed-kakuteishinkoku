# 帳簿や証憑を消したり壊したりする検査の、最初に読み込む。使い捨ての環境でなければ、何もせずに止める。
#
# 使い捨てとするのは、GitHub Actions の中か、check-full.sh が作った写しの中だけ。
# 写しの中では、本物とは別の名前の環境（-check で終わる COMPOSE_PROJECT_NAME）を使う。
if [ "${GITHUB_ACTIONS:-}" != true ]; then
  if [ ! -f .disposable ]; then
    echo "帳簿や証憑を消すので、手元では scripts/check-full.sh から実行してください" >&2
    exit 1
  fi
  case ${COMPOSE_PROJECT_NAME:-} in
    ?*-check) ;;
    *) echo "本物と別の名前の環境で実行してください" >&2; exit 1 ;;
  esac
fi
