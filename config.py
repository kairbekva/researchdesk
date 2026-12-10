"""Declarative form metadata shared by API validation and browser UI."""
def f(key,label,kind='text',required=True,options=None,ref=None):
    return dict(key=key,label=label,type=kind,required=required,options=options,ref=ref)
EMP=lambda k,l:f(k,l,'ref',ref='employees')
AUTH=lambda:f('authors','Авторы кафедры','multi',ref='employees')
YEAR=lambda:f('year','Год','year')
NOTES=lambda:f('notes','Примечание','textarea',False)
CONFIG={
 'employees':dict(label='Преподаватели',fields=[f('name','ФИО'),f('position','Должность'),f('degree','Ученая степень',required=False),f('email','Email','email',False),f('department','Кафедра',required=False),f('active','Работает на кафедре','select',options=['1','0'])]),
 'publications':dict(label='Публикации',fields=[f('title','Название'),f('kind','Вид','select',options=['Статья','Монография','Тезисы','Учебное издание']),YEAR(),f('venue','Журнал / издательство'),f('doi','DOI',required=False),f('indexing','Индексация','select',options=['Без индексации','Scopus','Web of Science','РИНЦ','Другая']),f('status','Статус','select',options=['Черновик','Принята','Опубликована']),AUTH(),NOTES()]),
 'conferences':dict(label='Конференции',fields=[f('title','Название'),f('date','Дата','date'),f('location','Место / формат'),f('level','Уровень','select',options=['Международная','Национальная','Вузовская']),f('participants','Участники кафедры','multi',ref='employees'),NOTES()]),
 'projects':dict(label='Научные проекты',fields=[f('title','Название'),f('code','Шифр'),EMP('leader_id','Научный руководитель'),f('start_date','Начало','date'),f('end_date','Завершение','date'),f('status','Статус','select',options=['Планируется','В работе','Завершен','Приостановлен']),f('members','Команда','multi',False,ref='employees'),NOTES()]),
 'grants':dict(label='Гранты',fields=[f('title','Название'),f('number','Номер договора'),f('project_id','Проект','ref',ref='projects'),f('funder','Грантодатель'),f('amount','Объем по договору','money'),f('currency','Валюта','select',options=['KZT','RUB','USD','EUR']),YEAR(),f('status','Статус','select',options=['Заявка','Одобрен','Получен','Отклонен']),NOTES()]),
 'patents':dict(label='Патенты',fields=[f('title','Название'),f('number','Регистрационный номер'),f('date','Дата регистрации / заявки','date'),f('holder','Правообладатель'),f('status','Статус','select',options=['Заявка','Действует','Истек']),AUTH(),NOTES()]),
 'supervision':dict(label='Научное руководство',fields=[f('title','Тема работы'),f('student','ФИО исследователя'),f('level','Уровень','select',options=['Студент','Магистрант','Докторант','Аспирант']),EMP('supervisor_id','Научный руководитель'),YEAR(),f('status','Статус','select',options=['В работе','Защищена','Прекращена']),NOTES()]),
 'users':dict(label='Пользователи',fields=[f('username','Логин'),f('name','Имя'),f('password','Пароль (при изменении можно оставить пустым)','password',False),f('role','Роль','select',options=['admin','editor','viewer','teacher']),f('employee_id','Преподаватель (обязательно для teacher)','ref',False,ref='employees'),f('active','Активен','select',options=['1','0'])])
}
RELATIONS={'publications':('authors','publication_authors','publication_id'),'conferences':('participants','conference_participants','conference_id'),'projects':('members','project_members','project_id'),'patents':('authors','patent_authors','patent_id')}
