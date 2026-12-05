// Curated starter papers for the Verba Folio GitHub Pages Web Edition
window.VERBA_SAMPLE_PAPERS = [
  {
    paper_key: "cet6-2025-12-sample",
    exam: "cet6",
    title: "2025年12月 · 六级精读样卷（第1套）",
    transcript: "Good evening. The public library will keep its shared study room open until nine this month. Volunteers will show visitors how to use the digital archive. Please reserve a desk at the entrance if you plan to join the workshop.",
    tasks: [{
      uid: "cet6-2025-12-sample::translation::1", q_no: 1, type: "translation", time_limit_minutes: 30,
      prompt: "请将以下段落译成英文：近年来，一些城市的公共图书馆把闲置阅览室改造成共享学习空间。为了让不熟悉数字设备的读者也能使用在线资源，图书馆开设了由志愿者带领的小班课程。这些举措不仅提高了空间利用率，也让图书馆成为邻里互助的场所。然而，管理者仍需在协作需求与安静阅读之间取得平衡。",
      reference: "In recent years, public libraries in some cities have converted underused reading rooms into shared learning spaces. To make online resources accessible to readers who are unfamiliar with digital devices, libraries offer small classes led by volunteers. These initiatives have made better use of space and turned libraries into places where neighbors help one another. Library managers, however, still need to balance the demand for collaboration with the need for quiet reading.",
    }],
    listening_file: "2025-12/第1套/听力/听力音频.m4a",
    section: "reading",
    passage:
      "Public libraries in rapidly digitizing cities have quietly reinvented themselves as civic workshops rather than silent warehouses of print. " +
      "While circulation statistics for hardcover fiction have fluctuated over the past decade, demand for neighborhood study desks, language-exchange circles, " +
      "and open-access digital archives has risen steadily.\n\n" +
      "Critics sometimes argue that municipalities spend too heavily on physical branches when scholarly journals and popular titles can be streamed on demand. " +
      "Yet field studies show that screen access alone rarely bridges the mentorship gap for first-generation learners. What draws visitors through the doors is structured calm—" +
      "a shared table where focused attention feels ordinary and help is neither commercialized nor intrusive.",
    questions: [
      {
        uid: "cet6-2025-12-sample::reading::46",
        q_no: 46,
        stem: "What trend about public libraries is highlighted in the first paragraph?",
        options: [
          "A. Printed books have been completely replaced by online databases.",
          "B. Visitors increasingly value libraries as collaborative and quiet study spaces.",
          "C. Hardcover fiction borrowing has grown faster than digital archives.",
          "D. Libraries now focus exclusively on paid community workshops."
        ],
        answer: "B",
        explanation:
          "第一段指出公共图书馆已从单一藏书楼转型为 civic workshops，社区自习桌、语言角和开放数字档案需求稳步上升，因此 B 最贴合原文；A（completely replaced）、D（paid / exclusively）均属于过度绝对化。",
      },
      {
        uid: "cet6-2025-12-sample::reading::47",
        q_no: 47,
        stem: "Why do field studies suggest digital streaming alone is insufficient?",
        options: [
          "A. Online scholarly journals are too expensive for municipal budgets.",
          "B. Electronic screens often fail to provide structured focus and non-commercial mentorship.",
          "C. Most urban residents still lack home internet connections.",
          "D. Printed archives contain fewer errors than digital editions."
        ],
        answer: "B",
        explanation:
          "第二段第二、三句点明：仅有屏幕接入很难弥补初学者的辅导缺口（mentorship gap），人们走进实体馆需要的是结构化的专注氛围（structured calm）与非商业化的帮助（neither commercialized nor intrusive）。",
      }
    ]
  },
  {
    paper_key: "cet4-2025-12-sample",
    exam: "cet4",
    title: "2025年12月 · 四级仔细阅读样卷（第1套）",
    transcript: "Attention, students. The campus shuttle will leave from the east gate at half past eight. Bring your student card and a bottle of water. If it rains, the guide will meet you inside the museum entrance.",
    tasks: [{
      uid: "cet4-2025-12-sample::writing::1", q_no: 1, type: "writing", min_words: 120, max_words: 180, time_limit_minutes: 30,
      prompt: "Your university is inviting suggestions on how to reduce food waste in its dining halls. Write an essay of 120–180 words. Explain one reason why food is wasted, propose one practical change to the way meals are served, and describe how students could help.",
      reference: "Food waste in university dining halls often starts with the portions we are served. Students have different appetites, yet ordering a smaller lunch is not always an option. On a busy day I sometimes leave half a bowl of rice simply because the standard serving is too large.\n\nOur dining halls could offer a small portion as well as the regular one. Staff could clearly mark the two sizes and allow students to add more rice if they are still hungry. This would give students a choice without making the lunch queue much longer.\n\nStudents can help by choosing the smaller portion first and telling the dining hall which dishes are often left unfinished. A short trial in one dining hall would show whether the change reduces waste before the university introduces it across campus.",
    }],
    listening_file: "cet4/2025-12/第1套/听力/听力音频.m4a",
    section: "reading",
    passage:
      "Urban planners are rediscovering the modest pocket park—small green corners tucked between apartment blocks and bus stops. " +
      "Unlike vast suburban botanical gardens that require a weekend trip, a pocket park fits effortlessly into an everyday commute.\n\n" +
      "Measured by surface temperature alone, clusters of native trees and permeable gravel paths lower afternoon heat by several degrees. " +
      "More importantly, residents report greater willingness to walk short errands when shaded benches punctuate every few hundred meters.",
    questions: [
      {
        uid: "cet4-2025-12-sample::reading::46",
        q_no: 46,
        stem: "What is the main advantage of pocket parks compared with large botanical gardens?",
        options: [
          "A. They preserve a wider variety of rare tropical plants.",
          "B. They integrate naturally into residents' daily commuting routines.",
          "C. They require zero maintenance once native trees are planted.",
          "D. They completely replace neighborhood bus stops."
        ],
        answer: "B",
        explanation:
          "第一段对比指出大型植物园往往需要周末专程前往，而口袋公园能轻松融入日常通勤（fits effortlessly into an everyday commute），对应 B。",
      },
      {
        uid: "cet4-2025-12-sample::reading::47",
        q_no: 47,
        stem: "How do pocket parks encourage more short-distance walking?",
        options: [
          "A. By offering shaded resting spots at regular intervals.",
          "B. By banning private cars along main residential streets.",
          "C. By charging lower fees than commercial fitness centers.",
          "D. By installing indoor air-conditioned walkways."
        ],
        answer: "A",
        explanation:
          "第二段末句指出：每隔几百米设有阴凉长椅（shaded benches punctuate every few hundred meters），居民更愿意步行办理日常琐事。",
      }
    ]
  },
  {
    paper_key: "kaoyan-2025-sample",
    exam: "kaoyan",
    title: "考研英语 · 学术短篇精读样卷",
    transcript: "The lecturer distinguishes between a temporary improvement and a lasting change. She argues that a short experiment can reveal how people adapt to a new task. A longer study is needed to decide whether those habits persist outside the laboratory.",
    tasks: [{
      uid: "kaoyan-2025-sample::writing::1", q_no: 1, type: "writing", min_words: 90, max_words: 110, time_limit_minutes: 20,
      prompt: "Suppose your department is holding an exhibition about how research ideas change over time. Write an email of about 100 words to invite a visiting student, Alex, to the exhibition. Give the time and location, describe one exhibit, and explain why you think Alex would find it interesting. Sign your name as Li Ming.",
      reference: "Dear Alex,\n\nWould you like to join me at our department’s research exhibition this Friday at 3 p.m. in the library’s second-floor gallery?\n\nOne display puts a team’s lab notes beside its published paper. You can see where the researchers abandoned their original prediction and how they designed a new test after an unexpected result. I thought of you because you mentioned how frustrating it can be when your first experiment fails. The notes show how much a team can learn from a result it did not expect.\n\nLet me know if you can come, and we can meet at the library entrance.\n\nBest,\nLi Ming",
    }],
    section: "reading",
    passage:
      "When scientific breakthroughs are retold in textbooks, the narrative often acquires an illusion of inevitability: one decisive experiment neatly displaces an obsolete theory. " +
      "In archival notebooks, however, discovery rarely moves along so linear a track. Researchers routinely hold half-formed conjectures in suspension, testing contradictory instruments " +
      "before any consensus nomenclature emerges.\n\n" +
      "Recognizing this provisional texture does not diminish the authority of science; rather, it clarifies why replicability and open critique remain essential safeguards rather than mere procedural formalities.",
    questions: [
      {
        uid: "kaoyan-2025-sample::reading::21",
        q_no: 21,
        stem: "What does the author imply about textbook accounts of scientific breakthroughs?",
        options: [
          "A. They underestimate the importance of laboratory equipment.",
          "B. They tend to oversimplify the messy, iterative nature of real inquiry.",
          "C. They deliberately conceal disagreements among famous historians.",
          "D. They prioritize nomenclature over experimental data."
        ],
        answer: "B",
        explanation:
          "首句指出教科书叙述常制造“必然性错觉”（illusion of inevitability），而原始实验笔记显示探索很少呈线性（rarely moves along so linear a track），可见教科书将曲折探索过度简化了，选 B。",
      },
      {
        uid: "kaoyan-2025-sample::reading::22",
        q_no: 22,
        stem: "According to the second paragraph, why are open critique and replicability vital?",
        options: [
          "A. Because early conjectures are inherently tentative and require verification.",
          "B. Because scientific consensus is determined primarily by public opinion.",
          "C. Because textbook publishers demand standardized procedural formalities.",
          "D. Because archival notebooks are rarely preserved for future scholars."
        ],
        answer: "A",
        explanation:
          "第二段用 this provisional texture（试探性/暂定性特征）承接前文研究者悬置假说、测试冲突仪器的过程，说明可重复性与公开质疑是科学不可或缺的保障机制，故 A 正确。",
      }
    ]
  }
];
